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


class LLM(Protocol):
    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        """Send the prompt and return the model's answer as a dict matching `schema`."""
        ...


class AnthropicLLM:
    def __init__(self, model: str | None = None):
        import anthropic  # imported here so the offline tests don't need it

        self.client = anthropic.Anthropic()  # uses ANTHROPIC_API_KEY
        self.model = model or os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")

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
    def __init__(self, model: str | None = None):
        from google import genai  # imported here so the offline tests don't need it

        self.client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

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
            ),
        )
        if not response.text:
            raise RuntimeError("The model returned no answer.")
        return json.loads(response.text)


def get_llm() -> LLM:
    provider = os.getenv("LLM_PROVIDER", "gemini")
    if provider == "gemini":
        return GeminiLLM()
    if provider == "anthropic":
        return AnthropicLLM()
    raise ValueError(f"Unknown LLM_PROVIDER '{provider}'. Add a class for it in llm.py.")
