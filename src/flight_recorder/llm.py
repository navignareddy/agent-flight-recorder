"""Recorded client for a local Ollama model."""

import os
from typing import Any

import httpx

from .recorder import record_llm


class ModelUnavailable(RuntimeError):
    """The model could not be asked. The message says what to do about it."""


@record_llm(seed="options.seed")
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
    try:
        response = _post(url, model, messages, options, tools, format)
    except httpx.ConnectError as error:
        raise ModelUnavailable(
            f"Ollama is not answering at {url}. Open the Ollama app and try again."
        ) from error
    if response.status_code == 404:
        raise ModelUnavailable(f"The model {model} is not installed. Run: ollama pull {model}")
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


def _post(url, model, messages, options, tools, format) -> httpx.Response:
    return httpx.post(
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
