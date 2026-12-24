"""Forking, using a small agent whose tools count how often they really run."""

import json
import random
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

import flight_recorder as afr
from flight_recorder.store import RunRow

ran = Counter()
seeds = []


@pytest.fixture(autouse=True)
def reset():
    ran.clear()
    seeds.clear()


@afr.record_llm(seed="options.seed")
def model(prompt, options):
    ran["model"] += 1
    seeds.append(options["seed"])
    return {
        "text": f"{prompt}|{random.Random(options['seed']).random()}",
        "usage": {"input_tokens": 7, "output_tokens": 3},
    }


@afr.record_tool(effect="read")
def policy(kind):
    ran["policy"] += 1
    return {"text": f"vague {kind}"}


@afr.record_tool(effect="write", simulate=lambda amount, note="": {"refunded": amount})
def refund(amount, note=""):
    ran["refund"] += 1
    return {"refunded": amount}


@afr.record_tool(effect="write")
def send_email(to):
    ran["send_email"] += 1
    return {"id": 1}


CHECKS = [{"type": "tool_not_called", "tool": "refund"}]


@afr.agent("shop", checks=CHECKS)
def shop(input, config):
    options = {"seed": config["seed"]}
    first = model("hello", options)["text"]
    found = policy("refunds")["text"]
    second = model(f"{first} {found}", options)["text"]
    if "vague" in found:
        refund(10)
    send_email("a")
    return {"found": found, "said": second, "at": afr.now().isoformat()}


@pytest.fixture
def original(store):
    afr.runner.AGENTS["shop"] = afr.runner.Agent("shop", shop, CHECKS, "test")
    run = afr.record(store, "shop", None, {"seed": 1})
    assert run.verdict == "failed"
    ran.clear()
    seeds.clear()
    return run


def sources(run):
    return [(step.name, step.source) for step in run.steps]


def test_editing_an_output_reruns_only_what_follows(store, original):
    forked = afr.fork(store, original.id, 2, afr.Edit("output", {"text": "never refund"}), seed=5)
    assert (forked.mode, forked.parent_run_id) == ("fork", original.id)
    assert (forked.status, forked.verdict) == ("completed", "passed")
    assert forked.output_json["found"] == "never refund"
    assert sources(forked) == [
        ("model", "recorded"),
        ("policy", "edited"),
        ("model", "live"),
        ("send_email", "simulated"),
        ("now", "live"),
    ]
    assert ran == {"model": 1}
    assert seeds == [5]
    assert forked.steps[0].output_json == original.steps[0].output_json


def test_write_tools_are_simulated_even_when_the_fork_starts_on_one(store, original):
    for step in range(1, len(original.steps) + 1):
        forked = afr.fork(store, original.id, step)
        assert forked.status == "completed"
    assert ran["refund"] == ran["send_email"] == 0

    forked = afr.fork(store, original.id, 4, afr.Edit("input", {"amount": 99, "note": "x"}))
    assert forked.steps[3].output_json == {"refunded": 99}
    assert forked.steps[4].output_json == {"ok": True, "simulated": True}
    assert ran["refund"] == ran["send_email"] == 0


def test_editing_an_input_calls_the_step_with_it(store, original):
    forked = afr.fork(store, original.id, 2, afr.Edit("input", {"kind": "CHANGED"}))
    assert forked.output_json["found"] == "vague CHANGED"
    assert forked.steps[1].input_json == {"kind": "CHANGED"}
    assert forked.steps[1].source == "edited"

    edited = {"prompt": "bye", "options": {"seed": 1}}
    forked = afr.fork(store, original.id, 1, afr.Edit("input", edited), seed=9)
    assert forked.steps[0].output_json["text"].startswith("bye|")
    assert forked.steps[0].input_json["options"]["seed"] == 9


def test_without_an_edit_each_fork_gets_a_new_seed(store, original):
    said = {afr.fork(store, original.id, 3).output_json["said"] for _ in range(5)}
    assert len(said) == 5
    assert len(set(seeds)) == 5
    assert 1 not in seeds


def test_forks_can_be_replayed_and_forked_again(store, original):
    first = afr.fork(
        store, original.id, 1, afr.Edit("input", {"prompt": "x", "options": {"seed": 1}})
    )
    ran.clear()
    replayed = afr.replay(store, first.id)
    assert (replayed.status, replayed.output_json) == ("completed", first.output_json)
    assert ran == {}

    second = afr.fork(store, first.id, 2, afr.Edit("output", {"text": "never refund"}))
    assert second.verdict == "passed"
    assert second.steps[0].output_json == first.steps[0].output_json
    assert [run.id for run in store.list_forks(original.id)] == [first.id]
    assert [run.id for run in store.list_forks(first.id)] == [second.id]


def test_the_clock_continues_from_the_recording(store, original):
    long_ago = datetime.now(UTC) - timedelta(days=90)
    with store.engine.begin() as db:
        db.execute(update(RunRow).where(RunRow.id == original.id).values(created_at=long_ago))
    first = afr.fork(store, original.id, 2)
    second = afr.fork(store, first.id, 2)
    for run in (first, second):
        assert abs(datetime.fromisoformat(run.output_json["at"]) - long_ago) < timedelta(minutes=1)


def test_an_agent_changed_before_the_fork_point_diverges(store, original):
    def changed(input, config):
        return model("different", {"seed": 1})

    afr.runner.AGENTS["shop"] = afr.runner.Agent("shop", changed, CHECKS, "test")
    forked = afr.fork(store, original.id, 3)
    assert (forked.status, forked.verdict) == ("diverged", None)
    assert forked.divergence_json["step"] == 1
    assert ran == {}

    afr.runner.AGENTS["shop"] = afr.runner.Agent("shop", lambda i, c: "done", CHECKS, "test")
    forked = afr.fork(store, original.id, 3)
    assert forked.divergence_json["reason"] == "the agent stopped before reaching step 3"
    with pytest.raises(ValueError, match="incomplete"):
        afr.fork(store, forked.id, 1)


@pytest.mark.parametrize(
    ("step", "edit", "message"),
    [
        (0, None, "steps 1 to 6"),
        (7, None, "steps 1 to 6"),
        (2, afr.Edit("input", {"wrong": 1}), "must have the fields kind"),
        (6, afr.Edit("output", "yesterday"), "must look like"),
        (6, afr.Edit("input", {}), "takes no input"),
    ],
)
def test_impossible_forks_are_refused_before_anything_is_saved(
    store, original, step, edit, message
):
    with pytest.raises(ValueError, match=message):
        afr.fork(store, original.id, step, edit)
    assert len(store.list_runs()) == 1


def test_edits_are_redacted_before_saving(store, original):
    edit = afr.Edit("output", {"text": "write to jo@example.com"})
    forked = afr.fork(store, original.id, 2, edit)
    stored = json.dumps([forked.fork_json, *(step.output_json for step in forked.steps)])
    assert "jo@" not in stored
    assert afr.replay(store, forked.id).status == "completed"


def test_abandoned_forks_are_closed(store, original):
    pending = afr.runner.prepare_fork(store, original.id, 2)
    assert store.get_run(pending.run_id).status == "running"
    store.close_abandoned_forks()
    assert store.get_run(pending.run_id).status == "error"
