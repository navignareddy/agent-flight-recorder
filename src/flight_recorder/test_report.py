"""Check saved tests from the command line, with a report for GitHub Actions."""

import os
from pathlib import Path

from . import saved_tests
from .runner import AGENTS
from .saved_tests import SavedTest
from .stats import likely_range
from .store import ResultRow, RunRow, Store

LABELS = {
    "passed": "PASSED",
    "failed": "FAILED",
    "diverged": "NEEDS RE-RECORDING",
    "unproven": "NOT PROVEN YET",
    "error": "COULD NOT RUN",
}


def run_tests(store: Store, folder: Path, names: list[str], live: bool, update: bool) -> int:
    """Check tests and return the exit code: 1 if the agent failed or could not be checked."""
    tests = (
        [saved_tests.load_test(folder, name) for name in names]
        if names
        else saved_tests.load_tests(folder)
    )
    if not tests:
        print(f"There are no saved tests in {folder}. Save one with: afr save-test RUN_ID NAME")
        return 0
    for test in tests:
        if test.agent_name not in AGENTS:
            raise KeyError(test.agent_name)

    results = []
    for test in tests:
        if live:
            result = saved_tests.start_live_check(store, test)
            saved_tests.finish_live_check(store, test, result, on_run=_print_run)
        else:
            result = saved_tests.quick_check(store, test)
        results.append((test, result))
        print(f"{LABELS[result.outcome]:<19} {test.name}  {_counts(result)}")
        if result.message:
            print(f"    {result.message}")
        if update and result.outcome == "passed":
            run_id = saved_tests.passing_run(store, result)
            saved_tests.update_recording(store, folder, test, run_id)
            print(f"    Kept run {run_id} as the recording. Commit the changed file.")
    _report_to_github(results)

    # In a quick check a changed agent is a reason to look, not a failure: most prompt edits are
    # deliberate. In a live check anything but a pass means the agent is not known to work.
    acceptable = {"passed"} if live else {"passed", "diverged", "unproven"}
    return 0 if all(result.outcome in acceptable for _, result in results) else 1


def _print_run(run: RunRow) -> None:
    outcome = run.verdict or run.status
    print(f"    {run.id}  {outcome}  {run.duration_ms / 1000:.1f} s", flush=True)


def _counts(result: ResultRow) -> str:
    if not result.live:
        return ""
    low, high = likely_range(result.passes, result.runs)
    return (
        f"{result.passes} of {result.runs} runs passed, {result.required_pass_rate:.0%} required "
        f"(true rate likely {low:.0%} to {high:.0%})"
    )


def _report_to_github(results: list[tuple[SavedTest, ResultRow]]) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary:
        return
    lines = ["| Saved test | Outcome | Details |", "|---|---|---|"]
    for test, result in results:
        details = result.message or _counts(result) or "The replay matched the recording."
        lines.append(f"| {test.name} | {LABELS[result.outcome].capitalize()} | {details} |")
        if result.outcome != "passed":
            level = "error" if result.outcome in ("failed", "error") else "warning"
            print(f"::{level} title=Saved test {test.name}::{result.message or _counts(result)}")
    with open(summary, "a") as file:
        file.write("\n".join(lines) + "\n")
