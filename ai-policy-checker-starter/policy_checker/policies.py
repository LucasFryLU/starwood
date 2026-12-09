"""Read the policy documents and split them into numbered clauses.

A clause starts with its ID in bold (e.g. **AUP-3.2**) and runs until the
next clause or the next heading. The addendum can replace or add to earlier
clauses, so we also build a map of those overrides.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from .lookups import KIT_DIR  # lookups.py: the kit folder (or POLICY_KIT_DIR in the Worker)

POLICY_DIR = KIT_DIR / "policies"

# The README's ID pattern, wrapped in one group so we get the whole ID back.
CLAUSE_ID = r"((?:AUP|MAP)-\d+\.\d+|(?:ADD|DC)-\d+)"
CLAUSE_START = re.compile(r"^\*\*" + CLAUSE_ID + r"\*\*\s*(.*)$")
# "Replaces MAP-3.2." or "Adds to AUP-3.2." at the start of an addendum clause.
OVERRIDE = re.compile(r"^(Replaces|Adds to) " + CLAUSE_ID)


# Class: Clause (dataclass)
# What:  One numbered policy clause: its ID (e.g. "AUP-3.2"), its text and its source file.
# Used by: checker.py (CLAUSES: the prompt and the quoted citations in Answer).
@dataclass
class Clause:
    id: str
    text: str
    source: str  # file name, e.g. "addendum.md"


# Function: parse_clauses(policy_dir: Path = POLICY_DIR) -> dict[str, Clause]
# What:   Reads every policy file and splits it into clauses, keyed by clause ID.
# Why:    A bold ID starts a clause and a heading ends it, as the kit's README defines, so
#         bullet lists stay part of their clause (e.g. MAP-3.4).
def parse_clauses(policy_dir: Path = POLICY_DIR) -> dict[str, Clause]:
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


# Function: parse_overrides(clauses: dict[str, Clause]) -> tuple[dict[str, str], dict[str, str]]
# What:   Reads "Replaces X." / "Adds to X." at the start of addendum clauses.
# Output: a pair of dicts: (replaced_by, added_to), e.g.
#         ({"MAP-3.2": "ADD-2"}, {"ADD-5": "AUP-3.2"}).
# Used by: checker.py (prompt tags in policy_text(), citation fixes in validate()).
# Why:    The older documents were never edited, so which clause applies is worked out in code.
def parse_overrides(clauses: dict[str, Clause]) -> tuple[dict[str, str], dict[str, str]]:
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


# Function: find_policy_issues(clauses, replaced_by, added_to) -> list[str]
# What:   Finds addendum clauses that point at a clause that does not exist
#         (ADD-6 replaces AUP-7.1, which is not in any document).
# Used by: checker.py (POLICY_ISSUES, passed to the LLM in lookup_text()).
def find_policy_issues(clauses, replaced_by, added_to) -> list[str]:
    issues = []
    for target, by in replaced_by.items():
        if target not in clauses:
            issues.append(f"{by} replaces {target}, but no clause {target} exists.")
    for adder, target in added_to.items():
        if target not in clauses:
            issues.append(f"{adder} adds to {target}, but no clause {target} exists.")
    return issues
