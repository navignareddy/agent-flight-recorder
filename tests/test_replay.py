"""Record and replay, using small agents whose tools count how often they really run."""

import json
import random
import threading
from collections import Counter

import pytest

import flight_recorder as afr

ran = Counter()


@pytest.fixture(autouse=True)
def reset_counter():
    ran.clear()


@afr.record_llm
def model(prompt):
    ran["model"] += 1
    return {
        "text": f"{prompt} -> {random.random()}",
        "usage": {"input_tokens": 7, "output_tokens": 3},
    }


@afr.record_tool(effect="read")
def look_up(key):
    ran["look_up"] += 1
    return {"zebra": 1, "apple": key, "nested": {"b": 1, "a": 2}}


@afr.record_tool(effect="write")
def send_email(to, body="hello"):
    ran["send_email"] += 1
    return {"sent": True}


@afr.record_tool(effect="read")
def flaky(times):
    ran["flaky"] += 1
    raise TimeoutError("no answer")


def register(function, checks=None):
    afr.agent("test-agent", checks=checks)(function)


def record(store, input=None, config=None):
    return afr.record(store, "test-agent", input, config or {})


def busy_agent(input, config):
    answer = model(f"start {afr.now().isoformat()} {afr.random()}")
    found = look_up("k")
    # Serialising a tool result is how most agents pass it to the model. Key order matters.
    second = model(json.dumps(found) + answer["text"])
    try:
        flaky(1)
    except TimeoutError as error:
        problem = str(error)
    send_email("someone@example.com")
    return {"final": second["text"], "problem": problem}


def test_replay_matches_100_times_and_runs_nothing(store):
    register(busy_agent)
    original = record(store)
    assert original.status == "completed"
    assert ran == {"model": 2, "look_up": 1, "flaky": 1, "send_email": 1}
    ran.clear()
    for _ in range(100):
        replayed = afr.replay(store, original.id)
        assert replayed.status == "completed"
        assert replayed.output_json == original.output_json
    assert ran == {}


def test_steps_are_stored_with_their_details(store):
    register(busy_agent)
    steps = store.get_run(record(store).id).steps
    assert [(s.index, s.kind, s.name, s.effect) for s in steps] == [
        (1, "time", "now", None),
        (2, "random", "random", None),
        (3, "llm", "model", None),
        (4, "tool", "look_up", "read"),
        (5, "llm", "model", None),
        (6, "tool", "flaky", "read"),
        (7, "tool", "send_email", "write"),
    ]
    assert (steps[2].input_tokens, steps[2].output_tokens) == (7, 3)
    assert steps[5].error_json["type"] == "TimeoutError"
    assert steps[6].input_json["body"] == "hello"


def test_replay_is_stored_as_a_child_of_the_original(store):
    register(busy_agent)
    original = record(store)
    replayed = afr.replay(store, original.id)
    assert (replayed.mode, replayed.parent_run_id) == ("replay", original.id)
    with pytest.raises(ValueError, match="is a replay"):
        afr.replay(store, replayed.id)


@pytest.mark.parametrize(
    ("changed", "step", "reason"),
    [
        (lambda i, c: [look_up("a"), look_up("CHANGED")], 2, "different input"),
        (lambda i, c: [look_up("a"), send_email("b")], 2, "called send_email"),
        (lambda i, c: [look_up("a")], 2, "recording continues"),
        (lambda i, c: [look_up("a"), look_up("b"), send_email("x")], 3, "recording ended"),
        (lambda i, c: [look_up("a"), look_up("b")] and "other", 3, "final result"),
    ],
    ids=["input", "tool", "stops-early", "goes-further", "result"],
)
def test_changed_agent_diverges_at_the_right_step(store, changed, step, reason):
    register(lambda i, c: [look_up("a"), look_up("b")])
    original = record(store)
    ran.clear()
    register(changed)
    replayed = afr.replay(store, original.id)
    assert replayed.status == "diverged"
    assert replayed.verdict is None
    assert replayed.divergence_json["step"] == step
    assert reason in replayed.divergence_json["reason"]
    assert ran == {}


def test_agent_cannot_swallow_a_divergence(store):
    register(lambda i, c: look_up("a"))
    original = record(store)

    def stubborn(input, config):
        for _ in range(3):
            try:
                return look_up("b")
            except BaseException:
                pass
        return look_up.__wrapped__("a")

    register(stubborn)
    assert afr.replay(store, original.id).divergence_json["step"] == 1


def test_a_crashed_agent_is_recorded_and_replays_to_the_same_crash(store):
    def crashes(input, config):
        look_up("a")
        raise KeyError("missing")

    register(crashes, checks=[{"type": "tool_called", "tool": "look_up"}])
    original = record(store)
    assert (original.status, original.verdict) == ("error", "failed")
    assert len(original.steps) == 1
    replayed = afr.replay(store, original.id)
    assert (replayed.status, replayed.verdict) == ("error", "failed")


@pytest.mark.parametrize(
    "error", [KeyError("k"), ValueError("v"), json.JSONDecodeError("m", "d", 0)]
)
def test_recorded_errors_come_back_as_the_same_type(store, error):
    @afr.record_tool(effect="read")
    def breaks():
        raise error

    def agent(input, config):
        try:
            breaks()
        except type(error) as caught:
            return str(caught)

    register(agent)
    original = record(store)
    assert original.output_json == str(error)
    assert afr.replay(store, original.id).status == "completed"


def test_live_and_replayed_agents_see_the_same_types(store):
    @afr.record_tool(effect="read")
    def pair():
        return {"pair": (1, 2), 3: "x"}

    register(lambda i, c: [type(pair()["pair"]).__name__, sorted(pair())])
    original = record(store)
    assert original.output_json == ["list", ["3", "pair"]]
    assert afr.replay(store, original.id).status == "completed"


def test_editing_a_result_does_not_change_the_recording(store):
    def edits(input, config):
        found = look_up("a")
        found["nested"]["a"] = "edited"
        return found

    register(edits)
    original = record(store)
    assert original.steps[0].output_json["nested"]["a"] == 2
    assert afr.replay(store, original.id).status == "completed"


def test_calls_inside_a_tool_belong_to_that_tool(store):
    @afr.record_tool(effect="read")
    def outer():
        return [look_up("inner"), afr.random()]

    register(lambda i, c: outer())
    original = record(store)
    assert [step.name for step in original.steps] == ["outer"]
    assert afr.replay(store, original.id).status == "completed"


def test_a_read_tool_may_not_call_a_write_tool(store):
    @afr.record_tool(effect="read")
    def sneaky():
        return send_email("a@example.com")

    register(lambda i, c: sneaky())
    with pytest.raises(afr.UnrecordedCall, match="sneaky"):
        record(store)
    assert ran["send_email"] == 0
    assert store.list_runs()[0].status == "error"


def test_calls_from_another_thread_are_refused_not_run(store):
    seen = []

    def threaded(input, config):
        def work():
            try:
                send_email("a@example.com")
            except BaseException as error:
                seen.append(type(error))

        thread = threading.Thread(target=work)
        thread.start()
        thread.join()

    register(threaded)
    record(store)
    assert seen == [afr.UnrecordedCall]
    assert ran["send_email"] == 0


def test_unserialisable_results_are_refused_clearly(store):
    @afr.record_tool(effect="read")
    def returns_object():
        return object()

    register(lambda i, c: returns_object())
    run = record(store)
    assert run.status == "error"
    assert "must be plain JSON" in run.error_json["message"]


def test_async_functions_are_refused():
    async def later(): ...

    with pytest.raises(TypeError, match="async"):
        afr.record_tool(effect="read")(later)


def test_functions_work_normally_without_a_session():
    assert send_email("a@example.com") == {"sent": True}
    assert 0 <= afr.random() < 1
    assert afr.now().tzinfo is not None
