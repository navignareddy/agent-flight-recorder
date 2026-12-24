"""Run an agent while recording it, or replay an earlier run."""

import hashlib
import inspect
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .canonical import to_json_value
from .checks import CHECK_TYPES, failed_checks
from .recorder import (
    Divergence,
    RecordSession,
    ReplayDiverged,
    ReplaySession,
    activate,
    describe_error,
)
from .redact import redact
from .store import RunRow, Store, recorded_steps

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


def _run(agent: Agent, session: RecordSession | ReplaySession, input: Any, config: dict) -> dict:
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
    if agent.checks:
        failed = failed_checks(agent.checks, session.steps, result["output_json"])
        crashed = result["status"] == "error"
        result["failed_checks_json"] = failed
        result["verdict"] = "failed" if failed or crashed else "passed"
    store.finish_run(run_id, **result)
    return store.get_run(run_id)


def replay(store: Store, run_id: str) -> RunRow:
    """Run the agent's current code against a recording. No model or tool is called."""
    original = store.get_run(run_id)
    if original.mode != "record":
        raise ValueError(f"Run {run_id} is a replay. Replay {original.parent_run_id} instead.")
    if original.status == "running":
        raise ValueError(f"Run {run_id} never finished, so it cannot be replayed.")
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
