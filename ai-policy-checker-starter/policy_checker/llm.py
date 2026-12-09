"""The one place that talks to an LLM.

Everything else calls `get_llm().complete_json(system, user, schema)` and gets
a dict back, so swapping in another provider (Gemini, Groq, Ollama...) means
adding one class here and picking it with LLM_PROVIDER in .env
(gemini is the default; anthropic is the other option).
"""
import json
import os
from typing import Protocol

from dotenv import load_dotenv

load_dotenv()  # reads GEMINI_API_KEY / ANTHROPIC_API_KEY etc. from .env

TIMEOUT_SECONDS = 60  # give up on a request after this long instead of hanging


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
    # Raises an error if the model refuses, otherwise parses the text block with json.loads.
    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": user}],
            # Structured output: the API guarantees the reply is JSON matching `schema`.
            output_config={"format": {"type": "json_schema", "schema": schema}},
        )
        if response.stop_reason == "refusal":
            raise RuntimeError("The model declined to answer.")
        text = next(block.text for block in response.content if block.type == "text")
        return json.loads(text)


class GeminiLLM:
    # Creates the Gemini client from GEMINI_API_KEY with a timeout and one retry.
    # Model and thinking level come from GEMINI_MODEL and GEMINI_THINKING in .env.
    def __init__(self, model: str | None = None):
        from google import genai  # imported here so the offline tests don't need it
        from google.genai import types

        self.client = genai.Client(
            api_key=os.getenv("GEMINI_API_KEY"),
            http_options=types.HttpOptions(
                timeout=TIMEOUT_SECONDS * 1000,  # milliseconds
                retry_options=types.HttpRetryOptions(attempts=2),  # one retry on rate limits or server errors
            ),
        )
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
        # Gemini 3 models think before answering; "low" keeps a question to a few seconds.
        self.thinking = os.getenv("GEMINI_THINKING", "low").upper()

    # Sends one request to Gemini asking for JSON that matches the schema.
    # The system prompt goes in system_instruction; the reply text is parsed with json.loads.
    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        from google.genai import types

        response = self.client.models.generate_content(
            model=self.model,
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


# Reads LLM_PROVIDER from .env and returns the matching provider object.
# To add a provider, write a class with complete_json and add a branch here.
def get_llm() -> LLM:
    provider = os.getenv("LLM_PROVIDER", "gemini")
    if provider == "gemini":
        return GeminiLLM()
    if provider == "anthropic":
        return AnthropicLLM()
    raise ValueError(f"Unknown LLM_PROVIDER '{provider}'. Add a class for it in llm.py.")
