"""Run an agent while recording it, replay an earlier run, or fork one."""

import hashlib
import inspect
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .canonical import to_json_value
from .checks import CHECK_TYPES, failed_checks
from .recorder import (
    Divergence,
    Edit,
    ForkSession,
    RecordSession,
    ReplayDiverged,
    ReplaySession,
    Session,
    Step,
    activate,
    describe_error,
)
from .redact import redact
from .store import RunRow, Store, as_utc, recorded_steps

AgentFunction = Callable[[Any, dict], Any]


@dataclass(frozen=True)
class Agent:
    name: str
    function: AgentFunction
    checks: list[dict]
    code_version: str


AGENTS: dict[str, Agent] = {}


def agent(name: str, checks: list[dict] | None = None) -> Callable[[AgentFunction], AgentFunction]:
    """Register `function(input, config)` so it can be recorded and replayed by name."""
    checks = to_json_value(checks or [], "Checks")
    for check in checks:
        if check.get("type") not in CHECK_TYPES:
            raise ValueError(f"Unknown check type {check.get('type')!r}")

    def register(function: AgentFunction) -> AgentFunction:
        try:
            source = Path(inspect.getfile(function)).read_bytes()
            version = hashlib.sha256(source).hexdigest()[:12]
        except OSError:  # defined in a notebook or a shell
            version = "unknown"
        AGENTS[name] = Agent(name, function, checks, version)
        return function

    return register


def _run(agent: Agent, session: Session, input: Any, config: dict) -> dict:
    """Call the agent and describe how it ended."""
    started = time.perf_counter()
    result: dict[str, Any] = {"status": "completed", "output_json": None, "error_json": None}
    try:
        with activate(session):
            output = agent.function(input, config)
        result["output_json"] = redact(to_json_value(output, "The agent's result"))
    except ReplayDiverged:
        result["status"] = "diverged"
    except Exception as error:
        result["status"] = "error"
        result["error_json"] = describe_error(error)
    result["duration_ms"] = (time.perf_counter() - started) * 1000
    return result


def record(store: Store, agent_name: str, input: Any, config: dict) -> RunRow:
    """Run an agent for real and save everything it asked for."""
    agent = AGENTS[agent_name]
    input = to_json_value(input, "The input")
    config = to_json_value(config, "The config")
    run_id = store.create_run(
        agent_name=agent.name,
        code_version=agent.code_version,
        mode="record",
        input_json=redact(input),
        config_json=redact(config),
        checks_json=agent.checks,
    )
    session = RecordSession(lambda step: store.add_step(run_id, step))
    try:
        result = _run(agent, session, input, config)
    except BaseException as stop:
        # Ctrl-C, or a recording that cannot be trusted. Do not leave it marked as running.
        store.finish_run(run_id, status="error", error_json=describe_error(stop))
        raise
    result |= _judge(agent.checks, session.steps, result)
    store.finish_run(run_id, **result)
    return store.get_run(run_id)


def _judge(checks: list[dict], steps: list[Step], result: dict) -> dict:
    if not checks:
        return {}
    failed = failed_checks(checks, steps, result["output_json"])
    crashed = result["status"] == "error"
    return {"failed_checks_json": failed, "verdict": "failed" if failed or crashed else "passed"}


def load_source(store: Store, run_id: str) -> RunRow:
    """Load a run that has steps of its own to replay or fork."""
    run = store.get_run(run_id)
    if run.mode == "replay":
        raise ValueError(f"Run {run_id} is a replay. Use {run.parent_run_id} instead.")
    if run.status == "running":
        raise ValueError(f"Run {run_id} has not finished.")
    if run.status == "diverged":
        raise ValueError(f"Run {run_id} stopped before its own steps began, so it is incomplete.")
    return run


def replay(store: Store, run_id: str) -> RunRow:
    """Run the agent's current code against a recording. No model or tool is called."""
    original = load_source(store, run_id)
    agent = AGENTS[original.agent_name]
    steps = recorded_steps(original)
    session = ReplaySession(steps)
    replay_id = store.create_run(
        agent_name=agent.name,
        code_version=agent.code_version,
        mode="replay",
        parent_run_id=run_id,
        input_json=original.input_json,
        config_json=original.config_json,
        checks_json=original.checks_json,
    )
    try:
        result = _run(agent, session, original.input_json, original.config_json)
    except BaseException as stop:
        store.finish_run(replay_id, status="error", error_json=describe_error(stop))
        raise
    # The session remembers a divergence even if the agent caught the exception.
    divergence = session.divergence or _ending_divergence(original, result, session)
    if divergence:
        result["status"] = "diverged"
        result["divergence_json"] = asdict(divergence)
    else:
        result["failed_checks_json"] = original.failed_checks_json
        result["verdict"] = original.verdict
    store.finish_run(replay_id, **result)
    return store.get_run(replay_id)


def _ending_divergence(original: RunRow, result: dict, session: ReplaySession) -> Divergence | None:
    """Compare how the two runs ended, once every request has matched."""
    if session.position < len(session.recorded):
        step = session.recorded[session.position]
        return Divergence(
            session.position + 1,
            f"the agent stopped, but the recording continues with {step.name}",
            expected={"kind": step.kind, "name": step.name, "input": step.input},
        )
    expected = {"output": original.output_json, "error": original.error_json}
    actual = {"output": result["output_json"], "error": result["error_json"]}
    if expected != actual:
        return Divergence(
            len(session.recorded) + 1, "the agent's final result is different", expected, actual
        )
    return None


@dataclass
class PendingFork:
    """A fork that has been saved but not run. Lets a server answer before the model does."""

    run_id: str
    finish: Callable[[], RunRow]


def fork(
    store: Store,
    run_id: str,
    step: int,
    edit: Edit | None = None,
    seed: int | None = None,
    mode: str = "fork",
) -> RunRow:
    """Rerun a recorded run from one step, optionally with that step changed.

    Earlier steps come from the recording. Later ones run live, except write tools, which are
    simulated. With no edit this is a control: the same run given another chance.
    """
    return prepare_fork(store, run_id, step, edit, seed, mode).finish()


def prepare_fork(
    store: Store,
    run_id: str,
    step: int,
    edit: Edit | None = None,
    seed: int | None = None,
    mode: str = "fork",
) -> PendingFork:
    original = load_source(store, run_id)
    steps = recorded_steps(original)
    if not 1 <= step <= len(steps):
        raise ValueError(f"Run {run_id} has steps 1 to {len(steps)}, so it has no step {step}.")
    if edit:
        # The agent gets the redacted edit too, so that replaying the fork matches.
        edit = Edit(edit.field, redact(to_json_value(edit.value, "The edit")))
        _check_edit(steps[step - 1], edit)
    return _prepare(store, original, mode, step, edit, seed)


def rerun(store: Store, run_id: str) -> RunRow:
    """Run a recorded run again for a live check, with a new seed and no real side effects.

    A fork is forked again with the same edit. Any other run starts from the beginning.
    """
    original = load_source(store, run_id)
    step, edit = 0, None
    if original.fork_json:
        step = original.fork_json["step"]
        edit = Edit(**original.fork_json["edit"]) if original.fork_json["edit"] else None
    return _prepare(store, original, "test", step, edit).finish()


def _prepare(
    store: Store, original: RunRow, mode: str, step: int, edit: Edit | None, seed: int | None = None
) -> PendingFork:
    agent = AGENTS[original.agent_name]
    steps = recorded_steps(original)
    seed = secrets.randbits(31) if seed is None else seed
    fork = {"step": step, "edit": asdict(edit) if edit else None, "seed": seed}
    fork_id = store.create_run(
        agent_name=agent.name,
        code_version=agent.code_version,
        mode=mode,
        parent_run_id=original.id,
        input_json=original.input_json,
        config_json=original.config_json,
        checks_json=original.checks_json,
        # A test run from the beginning is not a fork, because it reuses nothing.
        fork_json=fork if step else None,
    )

    def finish() -> RunRow:
        session = ForkSession(
            steps,
            step,
            edit,
            seed,
            clock_offset=recorded_at(store, original) - datetime.now(UTC),
            save_step=lambda saved: store.add_step(fork_id, saved),
        )
        try:
            result = _run(agent, session, original.input_json, original.config_json)
        except BaseException as stop:
            store.finish_run(fork_id, status="error", error_json=describe_error(stop))
            raise
        divergence = session.divergence
        if not divergence and len(session.steps) < step:
            divergence = Divergence(
                len(session.steps) + 1, f"the agent stopped before reaching step {step}"
            )
        if divergence:
            result["status"] = "diverged"
            result["divergence_json"] = asdict(divergence)
        else:
            result |= _judge(original.checks_json, session.steps, result)
        store.finish_run(fork_id, **result)
        return store.get_run(fork_id)

    return PendingFork(fork_id, finish)


def _check_edit(step: Step, edit: Edit) -> None:
    if edit.field == "input":
        if step.kind not in ("llm", "tool"):
            raise ValueError(f"{step.name} takes no input to change. Change its output instead.")
        if not isinstance(edit.value, dict) or edit.value.keys() != step.input.keys():
            raise ValueError(f"The input must have the fields {', '.join(step.input)}.")
    elif step.kind == "time":
        try:
            aware = datetime.fromisoformat(edit.value).tzinfo is not None
        except (TypeError, ValueError):
            aware = False
        if not aware:
            raise ValueError("The time must look like 2026-12-24T09:30:00+00:00.")
    elif step.kind == "random" and not (
        isinstance(edit.value, int | float) and 0 <= edit.value < 1
    ):
        raise ValueError("The random number must be at least 0 and less than 1.")


def recorded_at(store: Store, run: RunRow) -> datetime:
    """When the live run at the root of a chain of forks and test runs began."""
    while run.parent_run_id:
        run = store.get_run(run.parent_run_id)
    return as_utc(run.created_at)
