# Ask Fern: AI Policy Checker

Answers "Can I use this AI tool for that?" from Fernhollow's policies only. Each answer has a verdict (`allowed`, `not_allowed`, `unclear` or `out_of_scope`), a plain explanation and the quoted clauses it relies on. Unclear questions go to the right owner from `owners.csv`.
**Live:** https://policy.lucasfry.com · Code: [`ai-policy-checker-starter/`](ai-policy-checker-starter/) (the kit's original brief is its `README.md`).

## How to run it
Setup is in [SETUP.md](ai-policy-checker-starter/SETUP.md): Python 3.13 venv, `pip install -r requirements.txt`, and a `.env` with `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` (Gemini also works).
```
cd ai-policy-checker-starter
python cli.py "Can I use Yak to reword a press release?"   # one question (no argument = interactive)
python cli.py --report                                     # R5: unclear/escalated summary for the policy team
pytest -v                                                  # R6: 8 example + 8 own cases (LLM) + offline unit tests
```
The web version (a Cloudflare Python Worker plus a single-page chat) and its deploy steps are in [web/README.md](ai-policy-checker-starter/web/README.md).

## How it works
1. **Look up in code (R3):** `policies.py` splits the Markdown into clauses and reads the addendum's "Replaces"/"Adds to" lines. `lookups.py` reads both CSVs, matches tool names and aliases (with typo matching via `difflib`) and flags data problems.
2. **One LLM call (R2):** the prompt holds every clause (replaced clauses are tagged) plus those lookup facts. Structured output forces JSON with a verdict, the cited IDs, an explanation and `escalate_to`.
3. **Validate in code:** `checker.validate()` drops made-up clause IDs, swaps replaced clauses for their replacements, quotes the real clause text, clears citations on out-of-scope answers, and escalates only unclear answers, always to a real owner (R4).
4. **Log (R5):** `logs/questions.jsonl`, plus `logs/escalations.jsonl` for handoffs. `--report` summarises them. The Worker logs to Cloudflare instead.

## What still fails, and why
- **Kit data gaps are reported, not fixed.** DocuLens is approved but has no data class, so any data question about it is `unclear`. "Scribe" is an alias of both MeetScribe and QuickScribe. ADD-6 replaces AUP-7.1, which doesn't exist. SheetSage's casing is normalised in code. None of this is guessed.
- **The LLM is the weak point.** Verdicts can vary between runs on borderline questions, and Gemini outages (503/504) made cases skip until I added a fallback model and switched to Claude Haiku. Typo matching misses names with two wrong letters ("dokulenz", score 0.75 < 0.85) by design.
- **Web logs don't persist.** The Worker has no disk, so its question log is in Cloudflare's logs, not in a file `--report` can read.

## What I'd do next
Store the web log in Cloudflare D1 so `--report` covers web questions. Add an LLM-judged faithfulness check (does the explanation match the quoted clause?). Run each test case several times to measure how stable the verdicts are. Make it a tool-using agent (`lookup_tool`, `escalate`).

## What I cut
A response cache, a database and user accounts. I kept one LLM call per question, with no agent loop, so it stays simple to explain and test.

## Time log *(Lucas: fill in your real hours)*
| Task | Time |
| --- | --- |
| Reading the brief and kit, design | _x h_ |
| Core checker, CLI and tests | _x h_ |
| LLM provider issues (Gemini → Claude) | _x h_ |
| Web version and deploy (stretch) | _x h_ |
| **Total** | _x h_ |
