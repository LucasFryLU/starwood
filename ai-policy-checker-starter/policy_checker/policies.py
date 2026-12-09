"""Read the policy documents and split them into numbered clauses.

A clause starts with its ID in bold (e.g. **AUP-3.2**) and runs until the
next clause or the next heading. The addendum can replace or add to earlier
clauses, so we also build a map of those overrides.
"""
import re
from dataclasses import dataclass
from pathlib import Path

POLICY_DIR = Path(__file__).resolve().parent.parent / "policies"

# The README's ID pattern, wrapped in one group so we get the whole ID back.
CLAUSE_ID = r"((?:AUP|MAP)-\d+\.\d+|(?:ADD|DC)-\d+)"
CLAUSE_START = re.compile(r"^\*\*" + CLAUSE_ID + r"\*\*\s*(.*)$")
# "Replaces MAP-3.2." or "Adds to AUP-3.2." at the start of an addendum clause.
OVERRIDE = re.compile(r"^(Replaces|Adds to) " + CLAUSE_ID)


@dataclass
class Clause:
    id: str
    text: str
    source: str  # file name, e.g. "addendum.md"


# Reads each policy file line by line: a bold clause ID starts a new clause.
# Following lines (like bullets) join the current clause until the next clause or heading.
def parse_clauses(policy_dir: Path = POLICY_DIR) -> dict[str, Clause]:
    """Return every clause in the policy folder, keyed by clause ID."""
    clauses: dict[str, Clause] = {}
    for path in sorted(policy_dir.glob("*.md")):
        current = None
        for line in path.read_text(encoding="utf-8").splitlines():
            match = CLAUSE_START.match(line)
            if match:
                current = Clause(match.group(1), match.group(2).strip(), path.name)
                clauses[current.id] = current
            elif line.startswith("#"):
                current = None  # a heading ends the clause
            elif current and line.strip():
                current.text += "\n" + line.strip()  # e.g. a bullet list
    return clauses


# Checks each clause's text for 'Replaces X' or 'Adds to X' at the start.
# Fills one map for replaced clauses and one for clauses that add to others.
def parse_overrides(clauses: dict[str, Clause]) -> tuple[dict[str, str], dict[str, str]]:
    """Return (replaced_by, added_to) maps built from the addendum.

    replaced_by["MAP-3.2"] == "ADD-2" means MAP-3.2 no longer applies.
    added_to["ADD-5"] == "AUP-3.2" means ADD-5 applies together with AUP-3.2.
    """
    replaced_by, added_to = {}, {}
    for clause in clauses.values():
        match = OVERRIDE.match(clause.text)
        if not match:
            continue
        kind, target = match.groups()
        if kind == "Replaces":
            replaced_by[target] = clause.id
        else:
            added_to[clause.id] = target
    return replaced_by, added_to


# Looks for addendum clauses that point at a clause ID that doesn't exist.
# Returns readable messages, which are passed to the LLM and can go in the README.
def find_policy_issues(clauses, replaced_by, added_to) -> list[str]:
    """Spot problems in the documents themselves, e.g. a clause that
    replaces a clause that does not exist (ADD-6 replaces AUP-7.1)."""
    issues = []
    for target, by in replaced_by.items():
        if target not in clauses:
            issues.append(f"{by} replaces {target}, but no clause {target} exists.")
    for adder, target in added_to.items():
        if target not in clauses:
            issues.append(f"{adder} adds to {target}, but no clause {target} exists.")
    return issues
