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
