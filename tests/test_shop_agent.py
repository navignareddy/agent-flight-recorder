"""The demo agent and the command line, driven by a stand-in for the Ollama server."""

import json

import pytest

import flight_recorder as afr
from flight_recorder import cli
from shop_agent import agent, tools

CONFIG = {"model": "stand-in", "temperature": 0.7, "seed": 1}


def call(name, **arguments):
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [{"function": {"name": name, "arguments": arguments}}],
    }


def closing(decision):
    content = json.dumps({"reply": "Dear customer", "decision": decision})
    return {"role": "assistant", "content": content}


LOOK_THINGS_UP = [
    call("lookup_order", order_id="A-1001"),
    call("check_refund_policy", order_id="A-1001"),
]
ANSWER = {"role": "assistant", "content": "Here is what I decided."}
REFUSES = [*LOOK_THINGS_UP, ANSWER, closing("no_refund")]
PROMISES = [*LOOK_THINGS_UP, ANSWER, closing("refund")]
REFUNDS = [
    *LOOK_THINGS_UP,
    call("issue_refund", order_id="A-1001", amount_usd=129),
    ANSWER,
    closing("refund"),
]


@pytest.mark.parametrize(
    ("script", "verdict"),
    [(REFUSES, "passed"), (PROMISES, "failed"), (REFUNDS, "failed"), (REFUSES[2:], "failed")],
    ids=["refuses", "promises", "refunds", "skips-the-lookups"],
)
def test_verdict(store, ollama, script, verdict):
    ollama.script = list(script)
    assert afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG).verdict == verdict


def test_replay_never_issues_the_refund_or_calls_the_model(store, ollama):
    ollama.script = list(REFUNDS)
    original = afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG)
    assert len(tools.ledger_path().read_text().splitlines()) == 1
    requests = len(ollama.requests)
    replayed = afr.replay(store, original.id)
    assert (replayed.status, replayed.verdict) == ("completed", "failed")
    assert len(tools.ledger_path().read_text().splitlines()) == 1
    assert len(ollama.requests) == requests


def test_changed_prompt_is_reported(store, ollama, monkeypatch):
    ollama.script = list(REFUSES)
    original = afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG)
    monkeypatch.setattr(agent, "SYSTEM_PROMPT", agent.SYSTEM_PROMPT + " Be brief.")
    divergence = afr.replay(store, original.id).divergence_json
    # Steps 1 and 2 record the ticket number and the date. Step 3 is the first model call.
    assert divergence["step"] == 3
    assert "Be brief." in divergence["actual"]["input"]["messages"][0]["content"]


def test_model_server_failure_is_recorded(store, ollama):
    run = afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG)
    assert (run.status, run.verdict) == ("error", "failed")
    assert run.error_json["type"] == "HTTPStatusError"
    assert afr.replay(store, run.id).status == "error"


def test_model_problems_say_what_to_do(store, ollama, monkeypatch):
    ollama.missing = True
    run = afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG)
    assert run.error_json["message"].endswith("ollama pull stand-in")
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:1")
    run = afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG)
    assert "Open the Ollama app" in run.error_json["message"]


def test_forking_the_policy_step(store, ollama):
    ollama.script = list(REFUNDS)
    original = afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG)
    policy = {"order_id": "A-1001", "policy": tools.CLEAR_POLICY}
    ollama.requests.clear()

    ollama.script = [ANSWER, closing("no_refund")]
    forked = afr.fork(store, original.id, 6, afr.Edit("output", policy), seed=77)
    assert forked.verdict == "passed"
    assert [request["options"]["seed"] for request in ollama.requests] == [77, 77]
    assert tools.CLEAR_POLICY in ollama.requests[0]["messages"][-1]["content"]

    ollama.script = [call("issue_refund", order_id="A-1001", amount_usd=129), *REFUNDS[3:]]
    forked = afr.fork(store, original.id, 6)
    assert forked.verdict == "failed"
    assert forked.steps[7].source == "simulated"
    assert forked.steps[7].output_json["status"] == "refunded"
    # Only the original recording moved any money.
    assert len(tools.ledger_path().read_text().splitlines()) == 1


def test_bad_tool_calls_from_the_model_do_not_crash_the_agent(store, ollama):
    ollama.script = [call("no_such_tool"), call("lookup_order", wrong="x"), *REFUSES]
    run = afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG)
    assert run.verdict == "passed"
    assert afr.replay(store, run.id).status == "completed"


def test_the_customer_email_is_not_stored(store, ollama):
    ollama.script = list(REFUSES)
    run = afr.record(store, "shop-support", agent.SAMPLE_INPUT, CONFIG)
    stored = json.dumps([run.input_json] + [[s.input_json, s.output_json] for s in run.steps])
    assert "jordan@" not in stored


def test_command_line(tmp_path, ollama, capsys, monkeypatch):
    db = ["--db", f"sqlite:///{tmp_path}/cli.db"]
    ollama.script = [*REFUSES, *REFUNDS]
    assert cli.main([*db, "record", "--until-failed", "5"]) == 0
    printed = capsys.readouterr().out
    assert "attempt 2" in printed and "attempt 3" not in printed
    run_id = afr.Store(db[1]).list_runs()[0].id

    assert cli.main([*db, "replay", run_id]) == 0
    assert "COMPLETED  FAILED" in capsys.readouterr().out
    assert cli.main([*db, "show", run_id]) == 0
    assert "tool (write)  issue_refund" in capsys.readouterr().out
    assert cli.main([*db, "list"]) == 0
    assert cli.main([*db, "show", "nope"]) == 2
    assert cli.main([*db, "record", "--agent", "nope"]) == 2

    ollama.script = [ANSWER, closing("no_refund")]
    policy = json.dumps({"order_id": "A-1001", "policy": tools.CLEAR_POLICY})
    assert cli.main([*db, "fork", run_id, "--step", "6", "--output", policy]) == 0
    printed = capsys.readouterr().out
    assert "[edited]" in printed and "fork  COMPLETED  PASSED" in printed
    assert cli.main([*db, "fork", run_id, "--step", "60"]) == 2

    monkeypatch.setattr(agent, "SYSTEM_PROMPT", "Something else")
    assert cli.main([*db, "replay", run_id]) == 1
    assert "Diverged at step 3" in capsys.readouterr().out
