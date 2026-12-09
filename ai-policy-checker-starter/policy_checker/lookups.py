"""Look things up in approved_tools.csv and owners.csv instead of asking the LLM."""
import csv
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


# Reads owners.csv into a dict keyed by topic.
# Each value is the full CSV row: owner_name, team and contact.
def load_owners(path: Path = OWNERS_CSV) -> dict[str, dict]:
    """Return owners keyed by topic, e.g. owners["legal"]["contact"]."""
    with open(path, newline="", encoding="utf-8") as f:
        return {row["topic"].strip(): row for row in csv.DictReader(f)}
