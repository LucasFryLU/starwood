"""The one place that talks to an LLM.

Everything else calls `get_llm().complete_json(system, user, schema)` and gets
a dict back, so swapping in another provider (Gemini, Groq, Ollama...) means
adding one class here and picking it with LLM_PROVIDER in .env
(gemini is the default; anthropic is the other option).
"""
import json
import os
from typing import Protocol

try:
    from dotenv import load_dotenv

    load_dotenv()  # reads GEMINI_API_KEY / ANTHROPIC_API_KEY etc. from .env
except ImportError:
    pass  # the Cloudflare Worker has no .env: its settings come from wrangler.jsonc and secrets

TIMEOUT_SECONDS = 30  # give up on a request after this long instead of hanging


class LLMUnavailable(Exception):
    """The provider is down, overloaded, rate limiting or timing out.

    This is not a wrong answer, so the tests skip instead of failing."""


class LLM(Protocol):
    # Interface only: every provider class must have this method with this signature.
    # It takes the system prompt, user message and JSON schema, and returns the parsed answer dict.
    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        """Send the prompt and return the model's answer as a dict matching `schema`."""
        ...


class AnthropicLLM:
    # Creates the Anthropic client from ANTHROPIC_API_KEY with a timeout and one retry.
    # The model comes from ANTHROPIC_MODEL in .env, defaulting to claude-haiku-5-5.
    def __init__(self, model: str | None = None):
        import anthropic  # imported here so the offline tests don't need it

        # Uses ANTHROPIC_API_KEY. One retry on rate limits or server errors.
        self.client = anthropic.Anthropic(timeout=TIMEOUT_SECONDS, max_retries=1)
        self.model = model or os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")

    # Sends one request to Claude with structured output so the reply is JSON matching the schema.
    # Outages become LLMUnavailable; a refusal raises an error; otherwise the text is parsed as JSON.
    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        import anthropic

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=4000,
                system=system,
                messages=[{"role": "user", "content": user}],
                # Structured output: the API guarantees the reply is JSON matching `schema`.
                output_config={"format": {"type": "json_schema", "schema": schema}},
            )
        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError) as error:
            raise LLMUnavailable(f"{self.model}: {error}") from error
        if response.stop_reason == "refusal":
            raise RuntimeError("The model declined to answer.")
        text = next(block.text for block in response.content if block.type == "text")
        return json.loads(text)


class AnthropicWorkerLLM:
    """Claude for the Cloudflare Worker (web/). Same job as AnthropicLLM, but async.

    The anthropic SDK is built for normal Python, so here we call the Messages API
    with the Worker's own fetch(), which waits on the network without using CPU time."""

    API_URL = "https://api.anthropic.com/v1/messages"

    # Keeps the API key and model given by the Worker (a secret and a var in wrangler.jsonc).
    # Nothing is read from .env here: a Worker has no .env file.
    def __init__(self, api_key: str, model: str = "claude-haiku-5-5"):
        self.api_key = api_key
        self.model = model

    # Sends the same request as AnthropicLLM.complete_json, as plain JSON over HTTP.
    # 429/5xx/529 become LLMUnavailable, other errors raise, and the reply text is parsed as JSON.
    async def complete_json(self, system: str, user: str, schema: dict) -> dict:
        from workers import fetch  # only exists inside a Cloudflare Worker

        body = {
            "model": self.model,
            "max_tokens": 4000,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"format": {"type": "json_schema", "schema": schema}},
        }
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        response = await fetch(self.API_URL, method="POST", headers=headers, body=json.dumps(body))
        if response.status == 429 or response.status >= 500:
            raise LLMUnavailable(f"{self.model}: HTTP {response.status}")
        data = json.loads(await response.text())
        if response.status != 200:
            raise RuntimeError(f"Anthropic API error {response.status}: {data.get('error', data)}")
        if data.get("stop_reason") == "refusal":
            raise RuntimeError("The model declined to answer.")
        text = next(block["text"] for block in data["content"] if block["type"] == "text")
        return json.loads(text)


class GeminiLLM:
    # Creates the Gemini client from GEMINI_API_KEY with a timeout and no SDK retries (we retry ourselves).
    # Main model, backup model and thinking level come from GEMINI_MODEL, GEMINI_FALLBACK_MODEL, GEMINI_THINKING.
    def __init__(self):
        from google import genai  # imported here so the offline tests don't need it
        from google.genai import types

        self.client = genai.Client(
            api_key=os.getenv("GEMINI_API_KEY"),
            http_options=types.HttpOptions(
                timeout=TIMEOUT_SECONDS * 1000,  # milliseconds
                retry_options=types.HttpRetryOptions(attempts=1),  # 1 = no hidden retries in the SDK
            ),
        )
        self.models = [os.getenv("GEMINI_MODEL", "gemini-3.8-flash")]
        fallback = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite")
        if fallback and fallback != self.models[0]:
            self.models.append(fallback)
        # Gemini 3 models think before answering; "low" keeps a question to a few seconds.
        self.thinking = os.getenv("GEMINI_THINKING", "low").upper()

    # Tries the main model; if Gemini is overloaded, rate limiting or times out, tries the backup once.
    # If every model is unavailable it raises LLMUnavailable; other errors (bad key...) raise straight away.
    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        problems = []
        for model in self.models:
            try:
                return self._ask(model, system, user, schema)
            except Exception as error:
                if not self._is_outage(error):
                    raise
                problems.append(f"{model}: {error}")
        raise LLMUnavailable(" | ".join(problems))

    # Sends one request to one Gemini model asking for JSON that matches the schema.
    # The system prompt goes in system_instruction; the reply text is parsed with json.loads.
    def _ask(self, model: str, system: str, user: str, schema: dict) -> dict:
        from google.genai import types

        response = self.client.models.generate_content(
            model=model,
            contents=user,
            config=types.GenerateContentConfig(
                system_instruction=system,
                # Structured output: ask for JSON that matches `schema`.
                response_mime_type="application/json",
                response_json_schema=schema,
                thinking_config=types.ThinkingConfig(thinking_level=self.thinking),
            ),
        )
        if not response.text:
            raise RuntimeError("The model returned no answer.")
        return json.loads(response.text)

    # True for errors that mean "try again later": 429 rate limit, any 5xx (503 busy, 504 deadline),
    # or a network timeout. False for our own mistakes, like a bad key (400) or wrong model name (404).
    @staticmethod
    def _is_outage(error: Exception) -> bool:
        from google.genai import errors

        if isinstance(error, errors.APIError):
            return error.code == 429 or error.code >= 500
        return "timeout" in type(error).__name__.lower()


# Reads LLM_PROVIDER from .env and returns the matching provider object.
# To add a provider, write a class with complete_json and add a branch here.
def get_llm() -> LLM:
    provider = os.getenv("LLM_PROVIDER", "gemini")
    if provider == "gemini":
        return GeminiLLM()
    if provider == "anthropic":
        return AnthropicLLM()
    raise ValueError(f"Unknown LLM_PROVIDER '{provider}'. Add a class for it in llm.py.")
