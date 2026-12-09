"""The one place that talks to an LLM.

Everything else calls `get_llm().complete_json(system, user, schema)` and gets
a dict back, so swapping in another provider (Gemini, Groq, Ollama...) means
adding one class here and picking it with LLM_PROVIDER in .env.
"""
import json
import os
from typing import Protocol

from dotenv import load_dotenv

load_dotenv()  # reads ANTHROPIC_API_KEY etc. from .env


class LLM(Protocol):
    def complete_json(self, system: str, user: str, schema: dict) -> dict:
        """Send the prompt and return the model's answer as a dict matching `schema`."""
        ...


class AnthropicLLM:
    def __init__(self, model: str | None = None):
        import anthropic  # imported here so the offline tests don't need it

        self.client = anthropic.Anthropic()  # uses ANTHROPIC_API_KEY
        self.model = model or os.getenv("CHECKER_MODEL", "claude-haiku-5-5")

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


def get_llm() -> LLM:
    provider = os.getenv("LLM_PROVIDER", "anthropic")
    if provider == "anthropic":
        return AnthropicLLM()
    raise ValueError(f"Unknown LLM_PROVIDER '{provider}'. Add a class for it in llm.py.")
