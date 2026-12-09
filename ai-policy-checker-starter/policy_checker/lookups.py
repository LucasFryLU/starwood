"""Look things up in approved_tools.csv and owners.csv instead of asking the LLM."""
import csv
# difflib is part of Python's standard library, so fuzzy matching needs no extra package
# (nothing new in requirements.txt, and it also runs unchanged in the Cloudflare Worker).
# We use difflib.get_close_matches() to catch misspelled tool names such as "Doculense".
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


@dataclass
class Tool:
    name: str
    aliases: list[str]
    status: str
    max_data_class: str  # "" when the CSV leaves it empty
    conditions: str
    issues: list[str] = field(default_factory=list)  # problems found in the CSV row


# Reads approved_tools.csv into Tool objects, fixing casing like 'Approved' -> 'approved'.
# Records problems in each row, such as an unknown status or a missing max_data_class.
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


# Builds a map from every lower-cased name and alias to its tools, then searches the question.
# Uses word boundaries so 'Scribe' doesn't match inside 'MeetScribe'; names with two tools are ambiguous.
def find_tools(question: str, tools: list[Tool]) -> tuple[list[Tool], dict[str, list[str]]]:
    """Find the tools a question mentions, by official name or any alias.

    Returns (matched tools, ambiguous names). A name is ambiguous when it
    belongs to more than one tool, e.g. "Scribe" is listed for both
    MeetScribe and QuickScribe.
    """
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


# ---------------------------------------------------------------------------
# Fuzzy matching of misspelled tool names
#
# find_tools() above only finds exact names. If someone types "Doculense", it finds
# nothing and the model would wrongly say the tool is not on the list. So when a word
# is close to a tool name, we guess the tool and tell the model what we assumed.
#
# How difflib scores two strings: SequenceMatcher.ratio() = 2 * M / T, where
#   M = number of characters in the matching blocks the two strings share, in order
#   T = total length of both strings
# Example: "doculense" vs "doculens" share the block "doculens" (M = 8),
#          T = 9 + 8 = 17, so ratio = 2 * 8 / 17 = 0.94. 1.0 means identical.
# difflib.get_close_matches(word, names, n, cutoff) scores the word against every
# name and returns at most n names with ratio >= cutoff, best first.
# ---------------------------------------------------------------------------

# How alike (0..1) a word must be to a tool name to count as a typo of it.
# 0.85 accepts a typo or two in a normal-length name, but not a different word:
#   "doculense" vs "doculens"  = 2*8/17 = 0.94  -> match (one extra letter)
#   "dcoulens"  vs "doculens"  = 2*7/16 = 0.88  -> match (two letters swapped)
#   "dokulenz"  vs "doculens"  = 2*6/16 = 0.75  -> no match (two letters wrong: too far)
#   "sheets"    vs "sheetsage" = 2*6/15 = 0.80  -> no match ("Google Sheets" is not SheetSage)
FUZZY_CUTOFF = 0.85

# Words and names shorter than this are never guessed, only matched exactly by find_tools().
# In a short string one wrong letter changes the ratio a lot, so short words like "yak",
# "lens" or "fern" and aliases like CL, NB, QS would match ordinary words by accident.
FUZZY_MIN_LENGTH = 5


# Lower-cases a name and drops spaces, hyphens and dots, so "Docu-Lens" and "doculens" compare equal.
# Used on both the tool names and the words of the question before fuzzy matching.
def _squash(text: str) -> str:
    # e.g. "Meet Scribe" -> "meetscribe", "Docu-Lens" -> "doculens", "Pen.Loft" -> "penloft".
    # Without this, a space or a capital letter would lower the ratio and hide a real match.
    return re.sub(r"[\s\-.]", "", text.lower())


# Finds tools the question names with a typo, e.g. "Doculense" -> DocuLens, using difflib.
# Returns (word as typed, tool) pairs; skips tools already found exactly and names shared by two tools.
def find_misspelled_tools(question: str, tools: list[Tool], already: list[Tool]) -> list[tuple[str, Tool]]:
    """Guess tools whose name is misspelled in the question.

    Each word, and each pair of neighbouring words ("Docu Lense"), is compared with
    every name and alias of at least FUZZY_MIN_LENGTH letters. Names that belong to
    more than one tool (e.g. "Scribe") are never guessed: that stays ambiguous.
    """
    # Step 1: build the list of names we can match against, squashed, with the tool(s) each belongs to.
    # e.g. owners["doculens"] = [DocuLens], owners["scribe"] = [MeetScribe, QuickScribe].
    owners: dict[str, list[Tool]] = {}
    for tool in tools:
        for name in [tool.name, *tool.aliases]:  # official name plus every alias from the CSV
            key = _squash(name)  # "MeetScribe" and "Meet Scribe" give the same key: keep the tool once
            # Skip short names (see FUZZY_MIN_LENGTH); otherwise add the tool if it is not there yet.
            if len(key) >= FUZZY_MIN_LENGTH and tool not in owners.setdefault(key, []):
                owners[key].append(tool)

    # Step 2: list what to compare. Every word of the question, e.g. "Doculense",
    # plus every pair of neighbouring words, e.g. "Docu Lense", because people split
    # names in two. A pair is squashed to one string ("doculense") before comparing.
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", question)  # words; hyphenated names stay whole
    phrases = words + [f"{a} {b}" for a, b in zip(words, words[1:])]

    # Step 3: compare each word or pair with the names and keep the confident guesses.
    guesses = []
    for phrase in phrases:
        typed = _squash(phrase)
        if len(typed) < FUZZY_MIN_LENGTH or typed in owners:
            continue  # too short to guess, or an exact name (find_tools handles those)
        # The single closest name with ratio >= FUZZY_CUTOFF, or [] if nothing is close enough.
        close = difflib.get_close_matches(typed, owners, n=1, cutoff=FUZZY_CUTOFF)
        # Never guess a name that belongs to two tools: "Scrib" is close to "scribe", but that is
        # both MeetScribe and QuickScribe, and picking one could turn a prohibited tool into an
        # approved one. Such a question should stay unclear instead.
        if not close or len(owners[close[0]]) > 1:
            continue
        tool = owners[close[0]][0]
        # Skip tools the question already names exactly, and tools already guessed from another word.
        if tool not in already and tool not in [t for _, t in guesses]:
            guesses.append((phrase, tool))  # keep the words as typed, so the answer can quote them

    # Each guess goes to checker.lookup_text(), which adds the tool's normal lookup line and the note
    # "Closest listed tool: DocuLens, assumed from 'Doculense'", so the model answers for DocuLens
    # and says in its explanation what it assumed. The code guesses; the model only reports it.
    return guesses


# Reads owners.csv into a dict keyed by topic.
# Each value is the full CSV row: owner_name, team and contact.
def load_owners(path: Path = OWNERS_CSV) -> dict[str, dict]:
    """Return owners keyed by topic, e.g. owners["legal"]["contact"]."""
    with open(path, newline="", encoding="utf-8") as f:
        return {row["topic"].strip(): row for row in csv.DictReader(f)}
