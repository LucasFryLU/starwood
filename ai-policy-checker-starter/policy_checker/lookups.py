"""Look things up in approved_tools.csv and owners.csv instead of asking the LLM."""
import csv
# difflib (standard library, no extra package) scores how alike two strings are as 2*M/T:
# M = matching characters, T = both lengths, so "doculense" vs "doculens" = 2*8/17 = 0.94.
import difflib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

# The folder holding approved_tools.csv, owners.csv and policies/. Normally the kit folder;
# the Cloudflare Worker sets POLICY_KIT_DIR because it unpacks these files somewhere else.
KIT_DIR = Path(os.getenv("POLICY_KIT_DIR") or Path(__file__).resolve().parent.parent)
TOOLS_CSV = KIT_DIR / "approved_tools.csv"
OWNERS_CSV = KIT_DIR / "owners.csv"

STATUSES = {"approved", "pilot", "under_review", "prohibited"}
DATA_CLASSES = ["Public", "Internal", "Confidential", "Restricted"]  # least to most sensitive


# Class: Tool (dataclass)
# What:  One row of approved_tools.csv, cleaned up, plus any problems found in that row.
# Used by: checker.py (TOOLS, lookup_text), web/src/worker.py (GET /api/tools).
# Why:   Named fields (tool.status) read better than CSV dicts and catch typos early.
@dataclass
class Tool:
    name: str
    aliases: list[str]
    status: str
    max_data_class: str  # "" when the CSV leaves it empty
    conditions: str
    issues: list[str] = field(default_factory=list)  # problems found in the CSV row


# Function: load_tools(path: Path = TOOLS_CSV) -> list[Tool]
# What:   Reads approved_tools.csv into Tool objects, normalising casing ("Approved" ->
#         "approved") and recording problems such as a missing max_data_class.
# Used by: checker.py, once at import (TOOLS).
# Why:    The CSV has inconsistent values; cleaning them once here means the rest of the
#         code, and the LLM, see consistent data.
def load_tools(path: Path = TOOLS_CSV) -> list[Tool]:
    tools = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            # Normalise casing, e.g. "Approved" -> "approved", "internal" -> "Internal".
            status = row["status"].strip().lower()
            data_class = row["max_data_class"].strip().capitalize()
            tool = Tool(
                name=row["tool"].strip(),
                aliases=[a.strip() for a in row["also_known_as"].split(";") if a.strip()],
                status=status,
                max_data_class=data_class,
                conditions=row["conditions"].strip(),
            )
            if status not in STATUSES:
                tool.issues.append(f"Unknown status '{row['status']}'.")
            if data_class and data_class not in DATA_CLASSES:
                tool.issues.append(f"Unknown data class '{row['max_data_class']}'.")
            if status in ("approved", "pilot") and not data_class:
                tool.issues.append(
                    "The list gives no max_data_class, so it does not say which data this tool may be used with."
                )
            tools.append(tool)
    return tools


# Function: find_tools(question: str, tools: list[Tool]) -> tuple[list[Tool], dict[str, list[str]]]
# What:   Finds the tools a question names exactly, by official name or alias.
# Output: a pair: (the matching Tool objects, the ambiguous names), e.g.
#         ([Tool(name="MeetScribe", ...)], {"scribe": ["MeetScribe", "QuickScribe"]}).
# Used by: lookup_text() in checker.py.
# Why:    Word boundaries (\b) stop "Scribe" matching inside "MeetScribe"; a name listed for
#         two tools is returned as ambiguous, so the model says it is unclear which is meant.
def find_tools(question: str, tools: list[Tool]) -> tuple[list[Tool], dict[str, list[str]]]:
    by_name: dict[str, list[Tool]] = {}
    for tool in tools:
        for name in [tool.name, *tool.aliases]:
            by_name.setdefault(name.lower(), []).append(tool)

    matched, ambiguous = [], {}
    for name, owners in by_name.items():
        if re.search(r"\b" + re.escape(name) + r"\b", question, re.IGNORECASE):
            if len(owners) > 1:
                ambiguous[name] = [t.name for t in owners]
            for tool in owners:
                if tool not in matched:
                    matched.append(tool)
    return matched, ambiguous


# 0.85 accepts a typo or two ("dcoulens" scores 0.88) but not a different word ("dokulenz" 0.75).
FUZZY_CUTOFF = 0.85
# Under 5 letters one wrong letter changes the score a lot, so short names must match exactly.
FUZZY_MIN_LENGTH = 5


# Function: _squash(text: str) -> str
# What:   Lower-cases and drops spaces, hyphens and dots: "Docu-Lens" -> "doculens".
# Why:    Used on tool names and question words alike, so spacing and case do not hide a match.
def _squash(text: str) -> str:
    return re.sub(r"[\s\-.]", "", text.lower())


# Function: find_misspelled_tools(question, tools: list[Tool], already: list[Tool]) -> list[tuple[str, Tool]]
# What:   Finds tools named with a typo, e.g. "Doculense" -> DocuLens, using difflib.
# Output: (word as typed, Tool) pairs; already holds the tools find_tools() found exactly.
# Used by: lookup_text() in checker.py, which tells the model which tool it assumed.
def find_misspelled_tools(question: str, tools: list[Tool], already: list[Tool]) -> list[tuple[str, Tool]]:
    # Every name and alias of 5+ letters, squashed, with the tool(s) it belongs to.
    owners: dict[str, list[Tool]] = {}
    for tool in tools:
        for name in [tool.name, *tool.aliases]:
            key = _squash(name)
            if len(key) >= FUZZY_MIN_LENGTH and tool not in owners.setdefault(key, []):
                owners[key].append(tool)

    # Each word, plus each pair of neighbouring words, since people split names ("Docu Lense").
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", question)
    phrases = words + [f"{a} {b}" for a, b in zip(words, words[1:])]
    guesses = []
    for phrase in phrases:
        typed = _squash(phrase)
        # Skip short words, and exact names (find_tools already found those).
        if len(typed) < FUZZY_MIN_LENGTH or typed in owners:
            continue
        # The single closest name scoring at least FUZZY_CUTOFF, or [] if none is close enough.
        close = difflib.get_close_matches(typed, owners, n=1, cutoff=FUZZY_CUTOFF)
        # Never guess a name shared by two tools ("Scrib": MeetScribe or QuickScribe?); it stays unclear.
        if not close or len(owners[close[0]]) > 1:
            continue
        tool = owners[close[0]][0]
        # Skip tools already named exactly or already guessed from another word.
        if tool not in already and tool not in [t for _, t in guesses]:
            guesses.append((phrase, tool))
    return guesses


# Function: load_owners(path: Path = OWNERS_CSV) -> dict[str, dict]
# What:   Reads owners.csv into a dict keyed by topic, e.g. owners["legal"]["contact"].
# Used by: checker.py (OWNERS: the escalate_to enum in response_schema() and validate()).
# Why:    Looking an owner up by topic is one dict access, with no searching.
def load_owners(path: Path = OWNERS_CSV) -> dict[str, dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return {row["topic"].strip(): row for row in csv.DictReader(f)}
