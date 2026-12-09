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


# Class: LLMUnavailable (an Exception)
# What:  Raised when the provider is down, overloaded, rate limiting or timing out.
# Used by: cli.py (prints "busy, try again"), web/src/worker.py (returns 503),
#          tests/test_cases.py (skips the case instead of failing it).
# Why:   An outage is not a wrong answer, so callers handle it differently from real errors.
class LLMUnavailable(Exception):
    """The provider is down, overloaded, rate limiting or timing out.

    This is not a wrong answer, so the tests skip instead of failing."""


# Class: LLM (a typing.Protocol, an interface)
# What:  Describes what every provider must offer: complete_json(system, user, schema) -> dict.
# Used by: check() in checker.py, which only relies on this method.
# Why:   Any class with that method fits (AnthropicLLM, GeminiLLM, the FakeLLM in the tests),
#        so swapping provider means adding one class here, without changing the checker.
class LLM(Protocol):
    # Method: complete_json(system: str, user: str, schema: dict) -> dict
    # What:   Sends the system prompt and user message, and returns the model's reply as a dict
    #         that matches schema (response_schema() in checker.py).
    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        ...


# Class: AnthropicLLM
# What:  The Claude provider for the CLI and tests, using the official anthropic SDK.
# Settings: ANTHROPIC_API_KEY and ANTHROPIC_MODEL from .env (default claude-haiku-5-5).
# Why:   Picked by get_llm() when LLM_PROVIDER=anthropic.
class AnthropicLLM:
    # Method: AnthropicLLM.__init__(model: str | None = None)
    # What:   Creates the SDK client with a 30-second timeout and one retry.
    # Why:    The SDK is imported here, not at the top, so the offline tests run without it.
    def __init__(self, model: str | None = None):
        import anthropic  # imported here so the offline tests don't need it

        # Uses ANTHROPIC_API_KEY. One retry on rate limits or server errors.
        self.client = anthropic.Anthropic(timeout=TIMEOUT_SECONDS, max_retries=1)
        self.model = model or os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")

    # Method: AnthropicLLM.complete_json(system, user, schema) -> dict
    # What:   One Messages API call with structured output, so the reply is JSON matching schema.
    # Errors: connection, rate limit and server errors become LLMUnavailable; a refusal raises.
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


# Class: AnthropicWorkerLLM
# What:  The Claude provider for the Cloudflare Worker (web/src/worker.py). Same request as
#        AnthropicLLM, but async, sent with the Worker's own fetch().
# Why:   The anthropic SDK is built for normal Python, so the Worker calls the Messages API
#        as plain JSON over HTTP; waiting on fetch() uses no CPU time on Cloudflare.
class AnthropicWorkerLLM:

    API_URL = "https://api.anthropic.com/v1/messages"

    # Method: AnthropicWorkerLLM.__init__(api_key: str, model: str = "claude-haiku-5-5")
    # What:   Keeps the key and model the Worker passes in (a secret and a var in wrangler.jsonc).
    # Why:    A Worker has no .env file, so nothing is read from the environment here.
    def __init__(self, api_key: str, model: str = "claude-haiku-5-5"):
        self.api_key = api_key
        self.model = model

    # Method: AnthropicWorkerLLM.complete_json(system, user, schema) -> dict   (async)
    # What:   Posts the same body as AnthropicLLM to api.anthropic.com and parses the reply.
    # Uses:   fetch() from the workers module, which only exists inside Cloudflare.
    # Errors: HTTP 429 and 5xx become LLMUnavailable; other errors and refusals raise.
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


# Class: GeminiLLM
# What:  The Gemini provider, using the google-genai SDK, with a fallback model.
# Settings: GEMINI_API_KEY, GEMINI_MODEL, GEMINI_FALLBACK_MODEL, GEMINI_THINKING from .env.
# Why:   The default provider (free key); picked by get_llm() when LLM_PROVIDER=gemini.
class GeminiLLM:
    # Method: GeminiLLM.__init__()
    # What:   Creates the client with a 30-second timeout and no hidden SDK retries, and lists
    #         the main model followed by the fallback model.
    # Why:    Retrying ourselves (complete_json) makes the fallback predictable and fast.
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

    # Method: GeminiLLM.complete_json(system, user, schema) -> dict
    # What:   Tries the main model, then the fallback if the first is busy or times out.
    # Errors: if every model is unavailable, raises LLMUnavailable; other errors (bad key,
    #         wrong model name) raise straight away, since retrying would not help.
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

    # Method: GeminiLLM._ask(model, system, user, schema) -> dict
    # What:   One request to one Gemini model, asking for JSON that matches schema.
    # Why:    Kept separate so complete_json() can loop over the main and fallback models.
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

    # Method: GeminiLLM._is_outage(error: Exception) -> bool   (static)
    # What:   True for "try again later" errors: 429, any 5xx, or a timeout. False for our own
    #         mistakes such as a bad key (400) or a wrong model name (404).
    @staticmethod
    def _is_outage(error: Exception) -> bool:
        from google.genai import errors

        if isinstance(error, errors.APIError):
            return error.code == 429 or error.code >= 500
        return "timeout" in type(error).__name__.lower()


# Function: get_llm() -> LLM
# What:   Reads LLM_PROVIDER from .env and returns GeminiLLM or AnthropicLLM (this file).
# Used by: check() in checker.py when no llm is passed in.
# Why:    The one place a provider is chosen; adding a provider means one more branch here.
def get_llm() -> LLM:
    provider = os.getenv("LLM_PROVIDER", "gemini")
    if provider == "gemini":
        return GeminiLLM()
    if provider == "anthropic":
        return AnthropicLLM()
    raise ValueError(f"Unknown LLM_PROVIDER '{provider}'. Add a class for it in llm.py.")
