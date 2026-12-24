import json

import pytest

import flight_recorder as afr
from flight_recorder import saved_tests
from flight_recorder.cli import main
from flight_recorder.stats import likely_range

CHECKS = [{"type": "output_matches", "pattern": "^good$"}]
moved_money = []


@afr.record_tool(effect="write")
def pay():
    moved_money.append(1)


@afr.record_tool(effect="read")
def look():
    return shop.answers.pop(0) if shop.answers else shop.default


def shop(input, config):
    pay()
    return look()


@pytest.fixture(autouse=True)
def agent():
    shop.answers, shop.default = [], "good"
    moved_money.clear()
    register(shop)


def register(function):
    afr.runner.AGENTS["shop"] = afr.runner.Agent("shop", function, CHECKS, "test")


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "flight_tests"


def save(store, folder, answer="good", **options):
    shop.answers = [answer]
    run = afr.record(store, "shop", {"q": 1}, {})
    moved_money.clear()
    return saved_tests.save_test(store, folder, run.id, "my-test", **options)


def live(store, test):
    return saved_tests.finish_live_check(store, test, saved_tests.start_live_check(store, test))


def test_quick_check_of_a_good_run(store, folder):
    save(store, folder)
    result = saved_tests.quick_check(store, saved_tests.load_test(folder, "my-test"))
    assert result.outcome == "passed"
    assert moved_money == []


def test_quick_check_works_from_the_file_alone(store, folder, tmp_path):
    save(store, folder)
    elsewhere = afr.Store(f"sqlite:///{tmp_path}/elsewhere.db")
    [test] = saved_tests.load_tests(folder)
    assert saved_tests.quick_check(elsewhere, test).outcome == "passed"
    assert live(elsewhere, test).outcome == "passed"


def test_a_changed_agent_needs_re_recording(store, folder):
    test = save(store, folder)
    register(lambda input, config: look())
    result = saved_tests.quick_check(store, test)
    assert result.outcome == "diverged"
    assert "changed at step 1" in result.message
    assert live(store, test).outcome == "passed"


@pytest.mark.parametrize(("good", "outcome"), [(8, "passed"), (7, "failed")])
def test_live_check_compares_the_pass_rate(store, folder, good, outcome):
    test = save(store, folder)
    shop.answers = ["good"] * good + ["bad"] * (10 - good)
    result = live(store, test)
    assert (result.outcome, result.passes, len(result.run_ids_json)) == (outcome, good, 10)
    assert store.list_results("my-test")[0].passes == good
    assert moved_money == []


def test_a_bug_is_saved_fixed_and_then_guarded(store, folder):
    test = save(store, folder, answer="bad", runs=3)
    assert saved_tests.quick_check(store, test).outcome == "unproven"
    shop.default = "bad"
    failed = live(store, test)
    assert failed.outcome == "failed"
    with pytest.raises(ValueError, match="Only a run that passed"):
        saved_tests.update_recording(store, folder, test, failed.run_ids_json[0])

    shop.default = "good"
    passed = live(store, test)
    run_id = saved_tests.passing_run(store, passed)
    saved_tests.update_recording(store, folder, test, run_id)
    test = saved_tests.load_test(folder, "my-test")
    assert saved_tests.quick_check(store, test).outcome == "passed"


def test_a_fork_is_checked_with_its_edit(store, folder, tmp_path):
    shop.answers = ["bad"]
    run = afr.record(store, "shop", None, {})
    forked = afr.fork(store, run.id, 2, afr.Edit("output", "good"))
    test = saved_tests.save_test(store, folder, forked.id, "forked", runs=2)
    shop.default = "bad"  # the edit, not the tool, decides
    elsewhere = afr.Store(f"sqlite:///{tmp_path}/elsewhere.db")
    assert saved_tests.quick_check(elsewhere, test).outcome == "passed"
    assert live(elsewhere, test).outcome == "passed"
    register(lambda input, config: look())
    assert live(elsewhere, test).outcome == "diverged"


def test_no_model_is_not_reported_as_a_failing_agent(store, folder, monkeypatch):
    from flight_recorder.llm import ollama_chat

    test = save(store, folder)
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:1")
    register(lambda input, config: ollama_chat("m", [], {}))
    result = live(store, test)
    assert result.outcome == "error"
    assert "Open the Ollama app" in result.message
    assert len(result.run_ids_json) == 1


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"name": "../evil"}, "small letters"),
        ({"name": "Has Spaces"}, "small letters"),
        ({"name": "my-test"}, "already a test"),
        ({"runs": 0}, "from 1 to 100"),
        ({"required_pass_rate": 0}, "above 0%"),
    ],
)
def test_bad_settings_are_refused(store, folder, change, message):
    save(store, folder)
    run_id = store.list_runs()[0].id
    with pytest.raises(ValueError, match=message):
        saved_tests.save_test(store, folder, run_id, **{"name": "other"} | change)
    assert [path.name for path in folder.iterdir()] == ["my-test.json"]


def test_a_run_without_checks_cannot_be_a_test(store, folder):
    afr.runner.AGENTS["shop"] = afr.runner.Agent("shop", shop, [], "test")
    run = afr.record(store, "shop", None, {})
    with pytest.raises(ValueError, match="no checks"):
        saved_tests.save_test(store, folder, run.id, "x")


def test_likely_range():
    # Reference values for the Wilson interval at 95%.
    assert likely_range(10, 10) == pytest.approx((0.722, 1.0), abs=0.001)
    assert likely_range(0, 10) == pytest.approx((0.0, 0.278), abs=0.001)
    assert likely_range(8, 10) == pytest.approx((0.490, 0.943), abs=0.001)


def test_command_line_and_github_report(tmp_path, folder, capsys, monkeypatch):
    url = f"sqlite:///{tmp_path}/cli.db"
    base = ["--db", url, "--tests-folder", str(folder)]
    assert main([*base, "test"]) == 0
    assert "no saved tests" in capsys.readouterr().out

    shop.answers = ["bad"]
    run = afr.record(afr.Store(url), "shop", None, {})
    assert main([*base, "save-test", run.id, "late-refund", "--runs", "3"]) == 0
    assert main([*base, "save-test", run.id, "late-refund"]) == 2
    assert main([*base, "test", "nope"]) == 2

    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert main([*base, "test"]) == 0
    assert "::warning title=Saved test late-refund::" in capsys.readouterr().out
    shop.default = "bad"
    assert main([*base, "test", "--live"]) == 1
    printed = capsys.readouterr().out
    assert "0 of 3 runs passed" in printed and "::error" in printed
    shop.default = "good"
    assert main([*base, "test", "--live", "--update"]) == 0
    assert (
        json.loads((folder / "late-refund.json").read_text())["recording"]["run"]["verdict"]
        == "passed"
    )
    capsys.readouterr()
    assert main([*base, "test"]) == 0
    assert "PASSED" in capsys.readouterr().out
    assert "| late-refund | Failed | 0 of 3" in summary.read_text()
