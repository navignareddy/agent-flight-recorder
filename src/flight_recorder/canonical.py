"""JSON normalisation and request hashing."""

import hashlib
import json
from typing import Any


class NotRecordable(TypeError):
    """A value passed to or returned from a recorded call cannot be stored as JSON."""


def to_json_value(value: Any, where: str) -> Any:
    """Round-trip a value through JSON.

    The live run receives this normalised value too. Otherwise the agent would see a tuple
    while recording and a list while replaying, and could behave differently.
    """
    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError) as error:
        raise NotRecordable(
            f"{where} must be plain JSON (dict, list, str, int, float, bool, None): {error}"
        ) from error


def request_hash(kind: str, name: str, redacted_input: Any) -> str:
    payload = json.dumps(
        [kind, name, redacted_input], sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(payload.encode()).hexdigest()
