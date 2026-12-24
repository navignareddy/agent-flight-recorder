"""Recorded client for a local Ollama model."""

import os
from typing import Any

import httpx

from .recorder import record_llm


@record_llm
def ollama_chat(
    model: str,
    messages: list[dict],
    options: dict[str, Any],
    tools: list[dict] | None = None,
    format: dict | None = None,
) -> dict[str, Any]:
    """Send one chat request and return the assistant message and token counts.

    `format` is a JSON schema that the reply must follow.
    """
    url = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    if "://" not in url:
        url = f"http://{url}"
    response = httpx.post(
        f"{url}/api/chat",
        json={
            "model": model,
            "messages": messages,
            "tools": tools,
            "format": format,
            "options": options,
            "stream": False,
            "think": False,
        },
        timeout=300,
        trust_env=False,
    )
    response.raise_for_status()
    body = response.json()
    return {
        "message": body["message"],
        "done_reason": body.get("done_reason"),
        "usage": {
            "input_tokens": body.get("prompt_eval_count", 0),
            "output_tokens": body.get("eval_count", 0),
        },
    }
