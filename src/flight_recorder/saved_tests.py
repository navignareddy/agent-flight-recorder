"""Runs saved as tests, kept as JSON files so they are reviewed and versioned with the code.

There are two ways to check one:

- The quick check replays the recording. It needs no model. It shows whether the agent still asks
  for the same things, so it can say "nothing changed" but never "a changed agent still works".
- The live check runs the agent several times with a real model and measures how often it passes.
"""

import json
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .llm import ModelUnavailable
from .runner import load_source, recorded_at, replay, rerun
from .store import ResultRow, RunRow, Store

DEFAULT_FOLDER = Path("flight_tests")
DEFAULT_RUNS = 10
DEFAULT_REQUIRED = 0.8

_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


@dataclass
class SavedTest:
    name: str
    runs: int  # how many times the live check runs the agent
    required_pass_rate: float
    recording: dict[str, Any]

    @property
    def agent_name(self) -> str:
        return self.recording["run"]["agent_name"]

    @property
    def recording_passes(self) -> bool:
        return self.recording["run"]["verdict"] == "passed"


def save_test(
    store: Store,
    folder: Path,
    run_id: str,
    name: str,
    runs: int = DEFAULT_RUNS,
    required_pass_rate: float = DEFAULT_REQUIRED,
) -> SavedTest:
    if len(name) > 60 or not _NAME.fullmatch(name):
        raise ValueError("Use only small letters, digits and single dashes in the test's name.")
    if not 1 <= runs <= 100:
        raise ValueError("The number of live runs must be from 1 to 100.")
    if not 0 < required_pass_rate <= 1:
        raise ValueError("The required pass rate must be above 0% and at most 100%.")
    if _path(folder, name).exists():
        raise ValueError(f"There is already a test called {name}.")
    test = SavedTest(name, runs, required_pass_rate, _recording(store, run_id))
    _write(folder, test)
    return test


def load_tests(folder: Path) -> list[SavedTest]:
    return [SavedTest(**json.loads(path.read_text())) for path in sorted(folder.glob("*.json"))]


def load_test(folder: Path, name: str) -> SavedTest:
    for test in load_tests(folder):
        if test.name == name:
            return test
    raise KeyError(name)


def update_recording(store: Store, folder: Path, test: SavedTest, run_id: str) -> None:
    """Make a passing run the test's new recording."""
    recording = _recording(store, run_id)
    if recording["run"]["verdict"] != "passed":
        raise ValueError("Only a run that passed can become the new recording.")
    test.recording = recording
    _write(folder, test)


def quick_check(store: Store, test: SavedTest) -> ResultRow:
    result = _start(store, test, live=False)
    if not test.recording_passes:
        return store.save_result(
            result,
            outcome="unproven",
            message="This test was saved from a failed run. Fix the agent, then run the live check "
            "and keep a passing run as the recording.",
        )
    run = replay(store, store.import_run(test.recording))
    if run.divergence_json:
        divergence = run.divergence_json
        return store.save_result(
            result,
            outcome="diverged",
            message=f"The agent changed at step {divergence['step']}: {divergence['reason']}. Run "
            "the live check to see if it still works, and keep a passing run as the recording.",
            run_ids_json=[run.id],
        )
    return store.save_result(result, outcome="passed", passes=1, run_ids_json=[run.id])


def start_live_check(store: Store, test: SavedTest) -> ResultRow:
    return _start(store, test, live=True)


def finish_live_check(
    store: Store,
    test: SavedTest,
    result: ResultRow,
    on_run: Callable[[RunRow], None] = lambda run: None,
) -> ResultRow:
    """Run the agent `test.runs` times. Tools that change the outside world are simulated."""
    run_ids: list[str] = []
    passes = 0
    try:
        source = store.import_run(test.recording)
        for _ in range(test.runs):
            run = rerun(store, source)
            on_run(run)
            run_ids.append(run.id)
            if run.divergence_json:
                divergence = run.divergence_json
                message = (
                    f"The agent changed at step {divergence['step']}, before the edited step, so "
                    "this test no longer fits. Fork a new run and save that instead."
                )
                return store.save_result(
                    result, outcome="diverged", message=message, run_ids_json=run_ids
                )
            if run.error_json and run.error_json["type"] == ModelUnavailable.__name__:
                message = run.error_json["message"]
                return store.save_result(
                    result, outcome="error", message=message, run_ids_json=run_ids
                )
            passes += run.verdict == "passed"
            store.save_result(result, passes=passes, run_ids_json=list(run_ids))
    except BaseException as stop:
        store.save_result(result, outcome="error", message=f"The check stopped: {stop!r}")
        raise
    enough = passes / test.runs >= test.required_pass_rate
    return store.save_result(result, outcome="passed" if enough else "failed")


def passing_run(store: Store, result: ResultRow) -> str | None:
    """A run from a live check that could become the recording."""
    for run_id in result.run_ids_json:
        if store.get_run(run_id).verdict == "passed":
            return run_id
    return None


def _start(store: Store, test: SavedTest, live: bool) -> ResultRow:
    return store.create_result(
        test_name=test.name,
        live=live,
        outcome="running",
        passes=0,
        runs=test.runs if live else 1,
        required_pass_rate=test.required_pass_rate if live else 1.0,
        run_ids_json=[],
        commit_sha=_current_commit(),
    )


def _recording(store: Store, run_id: str) -> dict[str, Any]:
    """Export a run so that it stands alone, without the runs it came from."""
    run = load_source(store, run_id)
    if run.verdict is None:
        raise ValueError(f"Run {run_id} has no checks, so it cannot pass or fail as a test.")
    recording = store.export_run(run_id)
    recording["run"] |= {
        "mode": "fork" if run.fork_json else "record",
        "parent_run_id": None,
        "created_at": recorded_at(store, run).isoformat(),
    }
    return recording


def _path(folder: Path, name: str) -> Path:
    return folder / f"{name}.json"


def _write(folder: Path, test: SavedTest) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(test), indent=2, ensure_ascii=False)
    _path(folder, test.name).write_text(text + "\n")


def _current_commit() -> str | None:
    """The commit being tested, marked with + if there are uncommitted changes."""
    if sha := os.environ.get("GITHUB_SHA"):
        return sha[:7]
    try:
        described = subprocess.run(
            ["git", "describe", "--always", "--abbrev=7", "--exclude=*", "--dirty=+"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return described.stdout.strip() or None
