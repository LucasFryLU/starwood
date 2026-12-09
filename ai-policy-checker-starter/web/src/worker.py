"""Cloudflare Worker: the web API for the AI Policy Checker.

POST /api/check  {"question": "..."}  ->  the same Answer the CLI prints, as JSON.
GET  /api/tools                       ->  the tools in approved_tools.csv, for the page's side list.
The chat page (public/index.html) is served by Cloudflare as a static file.
"""
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from workers import Response, WorkerEntrypoint

# The checker reads its policies and CSVs from files. Wrangler only uploads Python files,
# so bundle_core.py packed them into kit_files.py; unpack them to /tmp before importing it.
# (In a Worker /tmp is in memory; tempfile.gettempdir() also works when tests run this on a PC.)
from kit_files import FILES

KIT_DIR = Path(tempfile.gettempdir()) / "policy_kit"
for name, text in FILES.items():
    (KIT_DIR / name).parent.mkdir(parents=True, exist_ok=True)
    (KIT_DIR / name).write_text(text, encoding="utf-8")
os.environ["POLICY_KIT_DIR"] = str(KIT_DIR)

from policy_checker import check_async  # noqa: E402  (must come after the files exist)
from policy_checker.checker import TOOLS  # noqa: E402
from policy_checker.llm import AnthropicWorkerLLM, LLMUnavailable  # noqa: E402
from policy_checker.logbook import make_record  # noqa: E402

MAX_QUESTION_CHARS = 500  # longer questions are refused before they reach the LLM


# Builds a JSON error reply, e.g. error(429, "Too many questions").
# The chat page shows the "error" text to the user.
def error(status: int, message: str) -> Response:
    return Response.json({"error": message}, status=status)


class Default(WorkerEntrypoint):
    # Cloudflare calls this for every request to /api/* (other paths are static files).
    # Sends POST /api/check to check() and GET /api/tools to tools(); anything else gets a 404.
    async def fetch(self, request):
        path = urlparse(request.url).path
        if path == "/api/check" and request.method == "POST":
            return await self.check(request)
        if path == "/api/tools" and request.method == "GET":
            return self.tools()
        return error(404, "Not found. The API is POST /api/check and GET /api/tools.")

    # Lists every tool from approved_tools.csv (already read and cleaned up by lookups.py).
    # The page shows them in its side list, so the list always matches the CSV.
    def tools(self):
        return Response.json([
            {"name": t.name, "aliases": t.aliases, "status": t.status, "max_data_class": t.max_data_class}
            for t in TOOLS
        ])

    # Rate limits by IP, validates the question, runs the checker and logs the answer.
    # Errors become short JSON messages; the API key never leaves the Worker.
    async def check(self, request):
        ip = request.headers.get("CF-Connecting-IP") or "unknown"
        if not await self.allowed(ip):
            return error(429, "Too many questions. Please wait a minute and try again.")

        try:
            question = str((await request.json()).get("question", "")).strip()
        except Exception:
            return error(400, 'Send JSON like {"question": "Can I use Yak for a press release?"}')
        if not question:
            return error(400, "Please type a question.")
        if len(question) > MAX_QUESTION_CHARS:
            return error(400, f"Please keep your question under {MAX_QUESTION_CHARS} characters.")

        llm = AnthropicWorkerLLM(self.env.ANTHROPIC_API_KEY, self.env.ANTHROPIC_MODEL)
        try:
            answer = await check_async(question, llm)
        except LLMUnavailable as e:
            print(json.dumps({"error": "llm_unavailable", "detail": str(e)}))
            return error(503, "The AI service is busy right now. Try again in a minute.")
        except Exception as e:
            print(json.dumps({"error": type(e).__name__, "detail": str(e)}))
            return error(500, "Something went wrong while checking. Please try again.")

        # A Worker has no disk to keep log files on, so the log record goes to Cloudflare's logs.
        print(json.dumps(make_record(answer)))
        return Response.json(answer.to_dict())

    # Asks Cloudflare's rate limiter (RATE_LIMITER in wrangler.jsonc) if this IP may ask again.
    # The limiter counts per IP; its answer arrives as a dict like {"success": True}.
    async def allowed(self, ip: str) -> bool:
        outcome = await self.env.RATE_LIMITER.limit({"key": ip})
        return outcome["success"] if isinstance(outcome, dict) else bool(outcome.success)
