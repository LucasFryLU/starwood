# Local setup

Python 3.13, with a virtual environment in `.venv/` (git-ignored).

```powershell
# first time only
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # then paste your Gemini key after GEMINI_API_KEY=
```

Each new terminal: `.\.venv\Scripts\Activate.ps1` (Git Bash: `source .venv/Scripts/activate`).
If PowerShell blocks the script, run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
Leave it with `deactivate`.

## Running the checker

```powershell
python cli.py "Can I use Yak to reword a press release?"   # one question
python cli.py                                              # interactive mode (empty line quits)
python cli.py --report                                     # unclear/escalated summary for the policy team
pytest -v                                                  # offline core tests + the 15 LLM cases
```

Every question is logged to `logs/questions.jsonl`; unclear answers also go to `logs/escalations.jsonl`.
The LLM cases are skipped when the key for the chosen provider is not set.

## Choosing the LLM

Set `LLM_PROVIDER` in `.env`:

- `gemini` (default): get a free key at https://aistudio.google.com/apikey and put it in `GEMINI_API_KEY`. Model: `GEMINI_MODEL` (default `gemini-3.8-flash`). If Gemini is busy (503/504/429) or takes over 30 seconds, it tries `GEMINI_FALLBACK_MODEL` (default `gemini-3.5-flash-lite`) once. If both are busy, the CLI says so and the test is skipped, not failed.
- `anthropic`: put a key in `ANTHROPIC_API_KEY`. Model: `ANTHROPIC_MODEL` (default `claude-haiku-5-5`).

## Code layout

| File | What it does |
| --- | --- |
| `policy_checker/policies.py` | Splits the policy Markdown into clauses; reads "Replaces"/"Adds to" from the addendum |
| `policy_checker/lookups.py` | Reads `approved_tools.csv` (alias matching, data problems) and `owners.csv` |
| `policy_checker/llm.py` | The only code that talks to an LLM (Gemini or Claude); add a class here for another provider |
| `policy_checker/checker.py` | `check(question)`: lookups, one LLM call, then validates the answer in code |
| `policy_checker/logbook.py` | JSONL logs and the `--report` summary |
| `cli.py` | Command line interface |
| `web/` | Web version on Cloudflare Workers (chat page + `POST /api/check`); see `web/README.md` |

## Reading the type hints (`question: str`, `raw: dict`, `-> tuple[...]`)

Python lets you label what type each argument and return value should be. These labels are
called **type hints**. Python does not check them while running; they are documentation that
editors and tools (and interviewers) can read. The pattern is:

```python
def name(argument: type, other: type = default) -> return_type:
```

Read `argument: type` as "argument, which is a type", and `-> return_type` as "and it gives back a return_type".

### `validate(question: str, raw: dict) -> Answer` (checker.py)

- `question: str`: the employee's question, a string, e.g. `"Can I use Doculense on a contract?"`.
- `raw: dict`: the LLM's reply, already parsed from JSON into a dictionary (key → value pairs), e.g.
  `{"verdict": "unclear", "cited_clauses": ["AUP-3.2"], "explanation": "...", "escalate_to": "approved_tools"}`.
  Its keys are fixed by `response_schema()`, so we know what to look for.
- `-> Answer`: it returns an `Answer` object (the dataclass at the top of checker.py).

So: "validate takes the question text and the model's raw dictionary, and returns a checked Answer."
`check(question: str, llm: LLM | None = None, log: bool = True) -> Answer` reads the same way;
`LLM | None = None` means "an LLM object, or None, and None if you leave it out".

### Tuple returns: `find_tools(...) -> tuple[list[Tool], dict[str, list[str]]]` (lookups.py)

A **tuple** is a fixed group of values returned together. Here the function returns two things at once:

1. `list[Tool]`: a list of `Tool` objects, the tools the question names.
2. `dict[str, list[str]]`: a dictionary whose keys are strings (a name) and whose values are lists
   of strings (the tools that share that name). These are the ambiguous names.

Example, for `"Can I use Scribe in a stand-up?"`:

```python
tools, ambiguous = find_tools("Can I use Scribe in a stand-up?", TOOLS)
# tools     == [Tool(name="MeetScribe", ...), Tool(name="QuickScribe", ...)]
# ambiguous == {"scribe": ["MeetScribe", "QuickScribe"]}
```

The line `tools, ambiguous = ...` **unpacks** the tuple: the first value goes into `tools`, the second
into `ambiguous`. The same idea appears in:

- `parse_overrides(...) -> tuple[dict[str, str], dict[str, str]]` (policies.py): returns
  `(replaced_by, added_to)`, e.g. `({"MAP-3.2": "ADD-2"}, {"ADD-5": "AUP-3.2"})`, unpacked as
  `REPLACED_BY, ADDED_TO = parse_overrides(CLAUSES)` in checker.py.
- `find_misspelled_tools(...) -> list[tuple[str, Tool]]` (lookups.py): a list of pairs, each
  `(word as typed, Tool)`, e.g. `[("Doculense", Tool(name="DocuLens", ...))]`.

### Other hints you will see

| Hint | Meaning | Example value |
| --- | --- | --- |
| `list[str]` | a list of strings | `["Yak", "Yak Bot"]` |
| `dict[str, Clause]` | keys are strings, values are `Clause` objects | `{"AUP-3.2": Clause(...)}` |
| `dict[str, dict]` | keys are strings, values are dictionaries | `{"legal": {"owner_name": "Tomas Herrera", ...}}` |
| `dict \| None` | a dictionary, or `None` (nothing) | `Answer.escalated_to` is `None` unless the answer is unclear |
| `-> None` | returns nothing; the function just does something (prints, writes a file) | `log_answer()` |

**One-line version for the interview:** "The hints say what goes in and what comes out. `raw: dict`
is the model's JSON reply as a dictionary, and `tuple[list[Tool], dict[...]]` means the function hands
back two results at once, which I unpack into two variables."
