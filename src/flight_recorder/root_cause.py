"""Find the step that caused a failure by swapping in steps from a run that passed.

For each step whose result differs between the failed run and the good one, two sets of forks are
compared. Both keep the failed run up to that step and run live after it:

- "swapped" forks give the agent the good run's result for the step
- "kept" forks give it the failed run's own result, as a control

If swapping passes clearly more often than keeping, the step's result matters. Later steps follow
from earlier ones, so the search goes from the first step on and stops at the first clear effect: a
wrong answer at the end can always be "fixed" by swapping it, but that does not explain it.
"""

import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from math import comb
from typing import Any

from .llm import ModelUnavailable
from .recorder import Edit, Step
from .runner import fork, load_source
from .store import RunRow, SearchRow, Store, recorded_steps

DEFAULT_RUNS = 10
DEFAULT_CONFIRM = 20
# Accept a wrong step this often at most, over all the steps tried in one search.
ERROR_RATE = 0.05


class Stopped(Exception):
    """The search ended early. The message says why."""


@dataclass
class Tally:
    passes: int = 0
    runs: int = 0
    run_ids: list[str] = field(default_factory=list)


@dataclass
class Candidate:
    """A step whose result differs between the two runs."""

    step: int
    name: str
    kind: str
    good_step: int
    before: Any
    after: Any
    swapped: Tally = field(default_factory=Tally)
    kept: Tally = field(default_factory=Tally)
    # Fresh forks made after the step looked guilty, so that a lucky streak does not count twice.
    confirm_swapped: Tally = field(default_factory=Tally)
    confirm_kept: Tally = field(default_factory=Tally)
    clear: bool = False


def find_good_run(store: Store, failed: RunRow) -> RunRow | None:
    """The newest passing run of the same agent with the same input."""
    for run in store.list_passing_runs(failed.agent_name):
        if run.id != failed.id and run.input_json == failed.input_json:
            return run
    return None


def candidates(failed: list[Step], good: list[Step]) -> list[Candidate]:
    """Pair up the two runs' steps and return the pairs with different results, in test order.

    The clock and random numbers differ between any two runs and rarely matter, so they come last.
    """
    keys = [[f"{step.kind} {step.name}" for step in steps] for steps in (failed, good)]
    matcher = SequenceMatcher(None, *keys, autojunk=False)
    found = [
        Candidate(bad.index, bad.name, bad.kind, better.index, bad.output, better.output)
        for block in matcher.get_matching_blocks()
        for bad, better in zip(
            failed[block.a : block.a + block.size],
            good[block.b : block.b + block.size],
            strict=True,
        )
        # A good step that raised an error has no result to swap in.
        if not better.error and (bad.error or _meaning(bad.output) != _meaning(better.output))
    ]
    return sorted(found, key=lambda item: (item.kind in ("time", "random"), item.step))


def _meaning(output: Any) -> Any:
    """A step's result without details that differ every time, such as token counts and call ids."""
    message = output.get("message") if isinstance(output, dict) else None
    if not isinstance(message, dict):
        return output
    calls = [call.get("function", {}) for call in message.get("tool_calls") or []]
    return [
        (message.get("content") or "").strip(),
        [(call.get("name"), call.get("arguments")) for call in calls],
    ]


def chance_of_luck(better: Tally, worse: Tally) -> float:
    """Fisher's exact test, one-sided: how often luck alone would give a gap this big."""
    passes = better.passes + worse.passes
    total = better.runs + worse.runs
    ways = sum(
        comb(better.runs, count) * comb(worse.runs, passes - count)
        for count in range(better.passes, min(better.runs, passes) + 1)
    )
    return ways / comb(total, passes)


def start_search(
    store: Store,
    failed_id: str,
    good_id: str | None = None,
    runs: int = DEFAULT_RUNS,
    confirm: int = DEFAULT_CONFIRM,
) -> SearchRow:
    failed = load_source(store, failed_id)
    if failed.verdict != "failed":
        raise ValueError("Only a run that failed its checks has a cause to find.")
    if not (5 <= runs <= 100 and 0 <= confirm <= 100):
        raise ValueError("Use 5 to 100 runs per step, and 0 to 100 to confirm.")
    good = load_source(store, good_id) if good_id else find_good_run(store, failed)
    if good is None:
        raise ValueError(
            "The search needs a run that passed with the same request, to compare with. Record "
            "one, or fork a step of this run and correct it."
        )
    if good.verdict != "passed" or good.agent_name != failed.agent_name:
        raise ValueError(f"Run {good.id} is not a passing run of {failed.agent_name}.")
    found = candidates(recorded_steps(failed), recorded_steps(store.get_run(good.id)))
    if not found:
        raise ValueError(f"No step differs between this run and {good.id}.")
    return store.create_search(
        run_id=failed.id,
        good_run_id=good.id,
        status="running",
        runs=runs,
        confirm=confirm,
        candidates_json=[asdict(candidate) for candidate in found],
    )


def finish_search(
    store: Store,
    search: SearchRow,
    stop: threading.Event | None = None,
    on_run: Callable[[Candidate, str, RunRow], None] = lambda candidate, group, run: None,
) -> SearchRow:
    failed = store.get_run(search.run_id)
    good_steps = recorded_steps(store.get_run(search.good_run_id))
    found = candidates(recorded_steps(failed), good_steps)

    def save(**changes: Any) -> None:
        store.save_search(search, candidates_json=[asdict(item) for item in found], **changes)

    def measure(candidate: Candidate, group: str, runs: int) -> None:
        tally: Tally = getattr(candidate, group)
        if group.endswith("kept") and candidate.step == len(failed.steps):
            # Nothing runs after the last step, so keeping it gives the failed run again.
            tally.runs = runs
            save()
            return
        for _ in range(runs):
            if stop and stop.is_set():
                raise Stopped("You stopped the search.")
            if group.endswith("swapped"):
                output = good_steps[candidate.good_step - 1].output
                run = fork(store, failed.id, candidate.step, Edit("output", output), mode="search")
            else:
                # Running live from the next step keeps everything up to this one.
                run = fork(store, failed.id, candidate.step + 1, mode="search")
            on_run(candidate, group, run)
            if run.divergence_json:
                raise Stopped(
                    f"The agent's code has changed since this run: {run.divergence_json['reason']}."
                )
            if run.error_json and run.error_json["type"] == ModelUnavailable.__name__:
                raise Stopped(run.error_json["message"])
            tally.runs += 1
            tally.passes += run.verdict == "passed"
            tally.run_ids.append(run.id)
            save()

    try:
        for candidate in found:
            measure(candidate, "swapped", search.runs)
            measure(candidate, "kept", search.runs)
            luck = chance_of_luck(candidate.swapped, candidate.kept)
            if luck >= ERROR_RATE / len(found):
                continue
            if search.confirm:
                measure(candidate, "confirm_swapped", search.confirm)
                measure(candidate, "confirm_kept", search.confirm)
                luck = chance_of_luck(candidate.confirm_swapped, candidate.confirm_kept)
                if luck >= ERROR_RATE:
                    continue
            candidate.clear = True
            save(status="found", cause_step=candidate.step)
            return search
        save(status="not_found")
    except Stopped as reason:
        save(status="stopped", message=str(reason))
    except BaseException as problem:
        save(status="stopped", message=f"The search broke: {problem!r}")
        raise
    return search


def describe(search: SearchRow) -> str:
    """The conclusion in one sentence."""
    if search.status == "found":
        [cause] = [item for item in search.candidates_json if item["clear"]]
        prefix = "confirm_" if search.confirm else ""
        swapped, kept = cause[f"{prefix}swapped"], cause[f"{prefix}kept"]
        return (
            f"Step {cause['step']} ({cause['name']}) caused the failure. With the good run's "
            f"result there, {swapped['passes']} of {swapped['runs']} runs passed. With its own "
            f"result, {kept['passes']} of {kept['runs']} did."
        )
    if search.status == "not_found":
        return (
            "No single step explains the failure. It may take two changes together, or the "
            "effect may be too small to see with this many runs."
        )
    return search.message or "The search is still running."
