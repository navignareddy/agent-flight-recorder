"""Root-cause search on a small agent whose answer depends on known steps."""

import random
import threading

import pytest

import flight_recorder as afr
from flight_recorder import root_cause
from flight_recorder.cli import main
from flight_recorder.root_cause import Tally, chance_of_luck

CHECKS = [{"type": "output_matches", "pattern": "^good$"}]
world = {}


@afr.record_tool(effect="read")
def greeting():
    return world["greeting"]


@afr.record_tool(effect="read")
def policy():
    return world["policy"]


@afr.record_llm(seed="seed")
def model(found, seed):
    """Follows the policy, but gets it wrong now and then."""
    slip = random.Random(seed).random() < world["slips"]
    right = found == "right"
    return {"message": {"content": "good" if right != slip else "bad"}, "usage": {"n": seed}}


@afr.record_tool(effect="write")
def send(answer):
    raise AssertionError("a write tool ran")


def shop(input, config):
    afr.random()
    greeting()
    answer = model(policy(), config["seed"])["message"]["content"]
    return answer


@pytest.fixture(autouse=True)
def agent(monkeypatch):
    # The same fork seeds every time, so that an unlucky streak of slips cannot fail a test.
    monkeypatch.setattr("flight_recorder.runner.secrets.randbits", random.Random(7).getrandbits)
    world.update(greeting="hello", policy="right", slips=0.0)
    afr.runner.AGENTS["shop"] = afr.runner.Agent("shop", shop, CHECKS, "test")


def record(store, **changes):
    before = dict(world)
    world.update(changes)
    run = afr.record(store, "shop", None, {"seed": 1})
    world.update(before)
    return run


def search(store, failed, **options):
    row = root_cause.start_search(store, failed.id, **options)
    return root_cause.finish_search(store, row)


def test_finds_the_faulty_step_and_not_its_consequence_or_a_decoy(store):
    good = record(store)
    failed = record(store, policy="wrong", greeting="hi")
    world.update(policy="wrong", slips=0.1)
    found = search(store, failed)
    assert (found.status, found.cause_step, found.good_run_id) == ("found", 3, good.id)
    tried = {item["step"]: item for item in found.candidates_json}
    # Greeting, policy, model, and last of all the random number.
    assert [item["step"] for item in found.candidates_json] == [2, 3, 4, 1]
    assert tried[2]["swapped"]["runs"] == tried[2]["kept"]["runs"] == 10
    assert not tried[2]["clear"]
    assert tried[3]["confirm_swapped"]["runs"] == 20
    # The model's wrong answer follows from the policy, so it need not be tried.
    assert tried[4]["swapped"]["runs"] == 0
    assert "Step 3 (policy) caused the failure" in root_cause.describe(found)
    assert {run.mode for run in store.list_runs() if run.fork_json} == {"search"}


def test_blames_the_model_when_everything_it_was_told_is_right(store):
    record(store)
    failed = record(store, slips=1.0)
    assert failed.verdict == "failed"
    found = search(store, failed)
    assert found.cause_step == 4


def test_says_so_when_no_step_explains_the_failure(store):
    good = record(store)
    failed = record(store, policy="wrong")

    # The run now fails whatever the steps say, so swapping them cannot help.
    def always_bad(input, config):
        shop(input, config)
        return "bad"

    afr.runner.AGENTS["shop"] = afr.runner.Agent("shop", always_bad, CHECKS, "test")
    found = search(store, failed, good_id=good.id, runs=5)
    assert (found.status, found.cause_step) == ("not_found", None)
    assert all(item["swapped"]["runs"] == 5 for item in found.candidates_json)
    assert "No single step" in root_cause.describe(found)


def test_refusals(store):
    good = record(store)
    with pytest.raises(ValueError, match="Only a run that failed"):
        root_cause.start_search(store, good.id)
    failed = record(store, policy="wrong")
    with pytest.raises(ValueError, match="is not a passing run"):
        root_cause.start_search(store, failed.id, good_id=failed.id)
    with pytest.raises(ValueError, match="5 to 100"):
        root_cause.start_search(store, failed.id, runs=1)


def test_needs_a_good_run_with_the_same_request(store):
    failed = record(store, policy="wrong")
    afr.record(store, "shop", "another request", {"seed": 1})
    with pytest.raises(ValueError, match="needs a run that passed"):
        root_cause.start_search(store, failed.id)


def test_stopping_and_changed_code(store):
    record(store)
    failed = record(store, policy="wrong")
    stop = threading.Event()
    stop.set()
    row = root_cause.start_search(store, failed.id)
    root_cause.finish_search(store, row, stop)
    assert store.get_search(row.id).message == "You stopped the search."

    afr.runner.AGENTS["shop"] = afr.runner.Agent("shop", lambda i, c: policy(), CHECKS, "test")
    found = search(store, failed)
    assert found.status == "stopped"
    assert "code has changed" in found.message


def test_chance_of_luck():
    # Reference values for Fisher's exact test, one-sided.
    assert chance_of_luck(Tally(10, 10), Tally(0, 10)) == pytest.approx(5.4e-6, rel=0.01)
    assert chance_of_luck(Tally(3, 4), Tally(1, 4)) == pytest.approx(0.2429, abs=1e-4)
    assert chance_of_luck(Tally(0, 10), Tally(0, 10)) == 1


def test_command_line(tmp_path, capsys):
    url = f"sqlite:///{tmp_path}/cli.db"
    local = afr.Store(url)
    record(local)
    failed = record(local, policy="wrong")
    options = ["root-cause", failed.id, "--runs", "5", "--confirm", "5"]
    assert main(["--db", url, *options]) == 0
    assert "Step 3 (policy) caused the failure" in capsys.readouterr().out
