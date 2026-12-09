# Web version (Cloudflare Worker)

A chat page at **https://policy.lucasfry.com** that answers the same questions as `cli.py`.
Everything runs on Cloudflare: no server to rent or keep running.

```
browser ──> public/index.html  (static file, served by Cloudflare)
        ──> POST /api/check    ──> src/worker.py ──> policy_checker.check_async() ──> Claude (Haiku)
```

| File | What it does |
| --- | --- |
| `src/worker.py` | The Worker: `POST /api/check` (rate limit, question checks, `check_async()`, Answer as JSON) and `GET /api/tools` (the tool list for the page) |
| `public/index.html` | The chat page: verdict badge, explanation, quoted clauses, escalation owner, and a side list of all tools |
| `bundle_core.py` | Copies `policy_checker/` and the policy files into `src/` before every dev/deploy |
| `wrangler.jsonc` | Cloudflare settings: domain, model, rate limit, logs |

How it reuses the CLI's code: `check_async()` in `policy_checker/checker.py` does the same three
steps as `check()` (lookups, one LLM call, validation in code). It is async because a Worker waits
on the network with `await`. `AnthropicWorkerLLM` in `policy_checker/llm.py` sends the same request as
`AnthropicLLM`, but with the Worker's `fetch()` instead of the anthropic SDK, so the Worker needs
no Python packages at all.

Protection: questions over 500 characters are refused, each visitor IP may ask 5 questions a
minute (Cloudflare's rate limiter), and the API key is a Cloudflare secret, never in the code or
the page. Every answer is printed as one JSON line, which Cloudflare keeps under
**Workers & Pages > policy-checker > Logs** (a Worker has no disk for `logs/questions.jsonl`).

## Deploy (first time)

You need Node.js 20+ (for Cloudflare's `wrangler` tool) and the Python venv from `SETUP.md`
activated, because `python bundle_core.py` runs before each deploy.

```powershell
cd ai-policy-checker-starter\web
npm install                                   # installs wrangler into web/node_modules
npx wrangler login                            # opens the browser: log in to Cloudflare, click Allow
npx wrangler secret put ANTHROPIC_API_KEY     # paste the key when asked (it is stored encrypted)
npx wrangler deploy
```

`deploy` prints two URLs: `https://policy-checker.<your-subdomain>.workers.dev` and
`policy.lucasfry.com`. The custom domain can take a few minutes to get its certificate.
To use a different address, change `pattern` in `wrangler.jsonc` and deploy again.

After a change to the policies, the CSVs or the code, run `npx wrangler deploy` again.

## Run it locally

```powershell
cd ai-policy-checker-starter\web
copy NUL .dev.vars                            # Git Bash: touch .dev.vars
# put this line in .dev.vars (git-ignored):  ANTHROPIC_API_KEY=sk-ant-...
npx wrangler dev                              # then open http://localhost:8787
```

## Watch the logs

```powershell
npx wrangler tail                             # live log of every question and error
```

## Tests

`tests/test_web.py` runs the Worker offline with a fake Cloudflare and a fake Claude
(`pytest -v` from `ai-policy-checker-starter/`). It checks the request sent to Claude, the
validated answer, escalation, the 400/429/503 errors and the 404.

## Limits on the free plan

The free plan gives a Worker 10 ms of CPU per request. Waiting for Claude does not count (that is
network time), and the policy parsing happens once at deploy time (Cloudflare snapshots the Worker
after its imports run). What is left per question is building the prompt and validating the
answer, which is small. If a request ever fails with Cloudflare error 1102 (CPU limit), the
Workers Paid plan ($5 a month) raises the limit to 30 seconds.
