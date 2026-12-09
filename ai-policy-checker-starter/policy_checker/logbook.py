"""Log every question (R5), write escalation records (R4) and build the report."""
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
QUESTIONS_LOG = LOG_DIR / "questions.jsonl"
ESCALATIONS_LOG = LOG_DIR / "escalations.jsonl"


# Function: _append(path: Path, record: dict) -> None
# What:   Appends one record as a JSON line (JSONL), creating the logs folder if needed.
# Why:    One line per record means appending never rewrites the file.
def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


# Function: make_record(answer: Answer) -> dict
# What:   Builds the log summary of one Answer (checker.py): time, question, verdict, cited
#         IDs, escalation topic, notes.
# Used by: log_answer() here (CLI) and web/src/worker.py (printed to Cloudflare's logs).
# Why:    One shared record shape for the file log and the web log.
def make_record(answer) -> dict:
    return {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "question": answer.question,
        "verdict": answer.verdict,
        "cited": [c["id"] for c in answer.citations],
        "escalated": answer.escalated_to is not None,
        "escalated_to": answer.escalated_to["topic"] if answer.escalated_to else None,
        "notes": answer.notes,
    }


# Function: log_answer(answer: Answer) -> None
# What:   Writes the record to logs/questions.jsonl (R5) and, if escalated, the owner
#         details to logs/escalations.jsonl (R4).
# Used by: check() in checker.py.
def log_answer(answer) -> None:
    record = make_record(answer)
    _append(QUESTIONS_LOG, record)
    if answer.escalated_to:
        _append(ESCALATIONS_LOG, {**record, "owner": answer.escalated_to, "explanation": answer.explanation})


# Function: read_log(path: Path = QUESTIONS_LOG) -> list[dict]
# What:   Reads a JSONL log back into a list of dicts; an empty list if nothing is logged yet.
def read_log(path: Path = QUESTIONS_LOG) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# Function: report(path: Path = QUESTIONS_LOG) -> str
# What:   The plain-text report for the policy team: verdict counts, escalated questions by
#         owner topic, and the clauses most involved in unclear answers.
# Used by: cli.py (python cli.py --report).
def report(path: Path = QUESTIONS_LOG) -> str:
    records = read_log(path)
    if not records:
        return "No questions logged yet."

    lines = [f"Questions logged: {len(records)}", ""]
    for verdict, count in Counter(r["verdict"] for r in records).most_common():
        lines.append(f"  {verdict:<13} {count}")

    escalated = [r for r in records if r["escalated"]]
    lines += ["", f"Unclear / escalated questions: {len(escalated)}"]
    by_topic: dict[str, list[dict]] = {}
    for r in escalated:
        by_topic.setdefault(r["escalated_to"], []).append(r)
    for topic, items in sorted(by_topic.items()):
        lines.append(f"\n  [{topic}] {len(items)} question(s)")
        for r in items:
            lines.append(f"    - {r['question']}  (cited: {', '.join(r['cited']) or 'none'})")

    cited = Counter(c for r in escalated for c in r["cited"])
    if cited:
        lines += ["", "Clauses most often involved in unclear answers (candidates to rewrite):"]
        lines += [f"  {clause}: {n}" for clause, n in cited.most_common(5)]
    return "\n".join(lines)
