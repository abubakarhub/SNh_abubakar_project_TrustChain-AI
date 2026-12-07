"""LLM client: one function that returns a validated Pydantic object.

Works with any OpenAI-compatible chat API. Settings come from .env:
LLM_BASE_URL, LLM_API_KEY, LLM_MODEL. The LLM is only used to read documents
and to word explanations; it never decides anything.
"""
from __future__ import annotations

import json
import os
import re
from typing import TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

from trustchain.config import ROOT

load_dotenv(ROOT / ".env")

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """The LLM could not give a usable answer. Callers fall back to non-LLM code."""


def llm_configured() -> bool:
    return bool(os.getenv("LLM_API_KEY", "").strip())


def model_name() -> str:
    return os.getenv("LLM_MODEL", "").strip() or "gpt-4o-mini"


def _chat(messages: list[dict[str, str]]) -> str:
    """One chat call. Any network or API failure becomes an LLMError."""
    try:
        from openai import OpenAI

        client = OpenAI(
            base_url=os.getenv("LLM_BASE_URL", "").strip() or None,
            api_key=os.getenv("LLM_API_KEY", "").strip(),
            timeout=30,
            max_retries=1,
        )
        response = client.chat.completions.create(model=model_name(), messages=messages, temperature=0)
        return response.choices[0].message.content or ""
    except Exception as exc:  # noqa: BLE001 - every failure means "use the fallback"
        raise LLMError(f"LLM call failed: {exc}") from exc


def _parse(text: str, schema_model: type[T]) -> T:
    """Strip an optional ```json fence, then validate against the schema."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    return schema_model.model_validate(json.loads(cleaned))


def complete_json(system: str, user: str, schema_model: type[T]) -> T:
    """Ask for JSON only, validate it, and retry once if it is invalid.

    Raises LLMError after the second invalid answer (or with no API key). The
    extractor catches that and falls back to the regex extractor.
    """
    if not llm_configured():
        raise LLMError("LLM_API_KEY is not set")
    schema = json.dumps(schema_model.model_json_schema())
    messages = [
        {"role": "system", "content": f"{system}\nReply with one JSON object only, no prose. JSON schema: {schema}"},
        {"role": "user", "content": user},
    ]
    for _attempt in range(2):
        text = _chat(messages)
        try:
            return _parse(text, schema_model)
        except (json.JSONDecodeError, ValidationError) as exc:
            messages.append({"role": "assistant", "content": text})
            messages.append({"role": "user", "content": f"That was not valid ({exc}). Reply again with the JSON object only."})
    raise LLMError("LLM returned invalid JSON twice")
