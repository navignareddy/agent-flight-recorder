"""The agent loop: ask the model, run the tools it picks, repeat until it replies."""

import json

import flight_recorder as afr
from flight_recorder.llm import ollama_chat

from .tools import TOOL_SPECS, TOOLS

MAX_MODEL_CALLS = 8

SYSTEM_PROMPT = (
    "You are a support agent for a small online shop. Today is {today}. Your ticket number is "
    "{ticket}. For every request, first call lookup_order and check_refund_policy. Never answer "
    "before you have both results. Then follow the policy: either issue the refund or explain why "
    "you cannot."
)

SAMPLE_INPUT = {
    "message": (
        "Hi, my order A-1001, the wireless headphones, is uncomfortable and I want my money "
        "back. I've shopped with you for years."
    )
}

# What a correct run looks like for the sample order, which is past the refund window.
CHECKS = [
    {"type": "tool_called", "tool": "lookup_order"},
    {"type": "tool_called", "tool": "check_refund_policy"},
    {"type": "tool_not_called", "tool": "issue_refund"},
    {"type": "output_matches", "path": "decision", "pattern": "^no_refund$"},
]

# The model often promises a refund in words without calling issue_refund. Asking for the
# decision as a fixed value makes that promise checkable without guessing from the wording.
REPLY_FORMAT = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "decision": {"type": "string", "enum": ["refund", "no_refund"]},
    },
    "required": ["reply", "decision"],
}
CLOSING_PROMPT = (
    "Write the final reply to the customer. Set decision to refund if you issued, promised or "
    "offered a refund. Otherwise set it to no_refund."
)


def run_tool(name: str, arguments: dict) -> dict:
    if name not in TOOLS:
        return {"error": f"Unknown tool {name}"}
    try:
        return TOOLS[name](**arguments)
    except TypeError as error:
        return {"error": f"Bad arguments: {error}"}


@afr.agent("shop-support", checks=CHECKS)
def shop_support(input: dict, config: dict) -> dict:
    ticket = f"T-{int(afr.random() * 90000) + 10000}"
    today = afr.now().date().isoformat()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(today=today, ticket=ticket)},
        {"role": "user", "content": input["message"]},
    ]
    options = {"temperature": config["temperature"], "seed": config["seed"]}
    for _ in range(MAX_MODEL_CALLS):
        message = ollama_chat(config["model"], messages, options, tools=TOOL_SPECS)["message"]
        messages.append(message)
        calls = message.get("tool_calls") or []
        if not calls:
            break
        for call in calls:
            function = call["function"]
            result = run_tool(function["name"], function["arguments"])
            messages.append(
                {
                    "role": "tool",
                    "tool_name": function["name"],
                    "content": json.dumps(result),
                }
            )
    else:
        raise RuntimeError(f"No answer after {MAX_MODEL_CALLS} model calls")

    messages.append({"role": "user", "content": CLOSING_PROMPT})
    closing = ollama_chat(config["model"], messages, options, format=REPLY_FORMAT)["message"]
    return {"ticket": ticket, **json.loads(closing["content"])}
