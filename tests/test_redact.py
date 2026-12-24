import json

import pytest

import flight_recorder as afr
from flight_recorder.redact import redact

CASES = [
    ("mail jo.b+x@mail.example.co.uk now", "mail [EMAIL] now"),
    ("card 4111 1111 1111 1111.", "card [CARD]."),
    ("order 1234567890123456", "order 1234567890123456"),  # fails the card checksum
    ("2026-12-24T03:28:51.711178+00:00", "2026-12-24T03:28:51.711178+00:00"),
    ({"password": 'a"b', "note": "ok"}, {"password": "[REDACTED]", "note": "ok"}),
    ({"a": [{"API_KEY": "k"}]}, {"a": [{"API_KEY": "[REDACTED]"}]}),
    ('{"password": "a\\"b", "n": 1}', '{"password": "[REDACTED]", "n": 1}'),
]


@pytest.mark.parametrize(("value", "expected"), CASES)
def test_redact(value, expected):
    assert redact(value) == expected
    assert redact(expected) == expected


def test_private_data_is_never_stored_and_replay_still_matches(store):
    @afr.record_tool(effect="read")
    def account():
        return {"email": "jo@example.com", "password": "hunter2", "cvv": 123}

    @afr.record_llm
    def model(text):
        return {"text": f"I will write to {json.loads(text)['email']}"}

    @afr.agent("private")
    def agent(input, config):
        return model(json.dumps(account()))["text"] + " from " + input["from"]

    run = afr.record(store, "private", {"from": "sam@example.com"}, {"api_key": "sk-1"})
    stored = json.dumps(
        [run.input_json, run.config_json, run.output_json]
        + [[step.input_json, step.output_json] for step in run.steps]
    )
    for secret in ("jo@", "sam@", "hunter2", "123", "sk-1"):
        assert secret not in stored
    assert afr.replay(store, run.id).status == "completed"
