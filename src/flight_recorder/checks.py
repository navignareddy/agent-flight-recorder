"""Rules that decide whether a finished run passed.

A check is plain JSON so it can be stored with the run. Checks look only at recorded facts
and never ask a model for an opinion, so the same run always gets the same verdict.
"""

import re
from typing import Any

from .recorder import Step


def _at_path(value: Any, path: str) -> Any:
    for key in path.split(".") if path else []:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _tools_called(steps: list[Step]) -> set[str]:
    return {step.name for step in steps if step.kind == "tool"}


def _text(output: Any, check: dict) -> str:
    value = _at_path(output, check.get("path", ""))
    return "" if value is None else str(value)


CHECK_TYPES = {
    "tool_called": lambda check, steps, output: check["tool"] in _tools_called(steps),
    "tool_not_called": lambda check, steps, output: check["tool"] not in _tools_called(steps),
    "output_matches": lambda check, steps, output: bool(
        re.search(check["pattern"], _text(output, check), re.IGNORECASE)
    ),
    "output_not_matches": lambda check, steps, output: (
        not re.search(check["pattern"], _text(output, check), re.IGNORECASE)
    ),
}


def failed_checks(checks: list[dict], steps: list[Step], output: Any) -> list[dict]:
    return [check for check in checks if not CHECK_TYPES[check["type"]](check, steps, output)]
