"""Decorators that route an agent's outside calls through a recording or a replay.

A session is either recording (run the call, save the result) or replaying (never run the
call, answer from the recording). With no session active the decorated functions behave
like ordinary functions.
"""

import functools
import inspect
import random as _random
import sys
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from .canonical import request_hash, to_json_value
from .redact import redact

Effect = Literal["read", "write"]


@dataclass
class Step:
    index: int
    kind: str
    name: str
    effect: Effect | None
    input: Any
    request_hash: str
    output: Any = None
    error: dict[str, str] | None = None
    latency_ms: float = 0.0
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass
class Divergence:
    """Where a replay stopped matching its recording."""

    step: int
    reason: str
    expected: dict[str, Any] | None = None
    actual: dict[str, Any] | None = None


@dataclass
class Call:
    kind: str
    name: str
    effect: Effect | None
    input: Any
    run: Callable[[], Any]


class ReplayDiverged(BaseException):
    """The agent asked for something the recording does not contain.

    This is a BaseException so that an agent's own `except Exception` retry loop cannot
    swallow it and carry on.
    """

    def __init__(self, divergence: Divergence):
        super().__init__(f"diverged at step {divergence.step}: {divergence.reason}")
        self.divergence = divergence


class UnrecordedCall(BaseException):
    """A recorded function was called where the active session cannot see it."""


class RecordedError(Exception):
    """Stands in for a recorded exception whose original type cannot be rebuilt."""


class Session(Protocol):
    def handle(self, call: Call) -> Any: ...


_session: ContextVar[Session | None] = ContextVar("flight_recorder_session", default=None)
_outer_call: ContextVar[Call | None] = ContextVar("flight_recorder_outer_call", default=None)
_active_sessions = 0
_active_lock = threading.Lock()


class activate:
    """Make a session current for the duration of a `with` block."""

    def __init__(self, session: Session):
        self._new_session = session

    def __enter__(self) -> None:
        global _active_sessions
        with _active_lock:
            _active_sessions += 1
        self._token = _session.set(self._new_session)

    def __exit__(self, *exc_info: object) -> None:
        global _active_sessions
        _session.reset(self._token)
        with _active_lock:
            _active_sessions -= 1


def _dispatch(call: Call) -> Any:
    session = _session.get()
    if session is None:
        # Context does not follow work into new threads. Running the call here would skip the
        # recording, or run a real write tool in the middle of a replay.
        if _active_sessions:
            raise UnrecordedCall(
                f"{call.name} was called from another thread while a run is being recorded or "
                "replayed. Call recorded functions from the thread that runs the agent."
            )
        return call.run()

    outer = _outer_call.get()
    if outer is not None:
        # The outer call's result already covers this one, and replay will not reach it.
        if call.effect == "write" and outer.effect != "write":
            raise UnrecordedCall(
                f"{outer.name} is not tagged as a write tool but it calls {call.name}, which is. "
                f'Tag {outer.name} with effect="write".'
            )
        return call.run()

    token = _outer_call.set(call)
    try:
        return session.handle(call)
    finally:
        _outer_call.reset(token)


class RecordSession:
    def __init__(self, save_step: Callable[[Step], None]):
        self._save_step = save_step
        self.steps: list[Step] = []

    def handle(self, call: Call) -> Any:
        call_input = redact(call.input)
        step = Step(
            index=len(self.steps) + 1,
            kind=call.kind,
            name=call.name,
            effect=call.effect,
            input=call_input,
            request_hash=request_hash(call.kind, call.name, call_input),
        )
        started = time.perf_counter()
        try:
            result = call.run()
            step.latency_ms = (time.perf_counter() - started) * 1000
            result = to_json_value(result, f"The result of {call.name}")
        except Exception as error:
            step.latency_ms = step.latency_ms or (time.perf_counter() - started) * 1000
            step.error = describe_error(error)
            self._append(step)
            raise
        step.output = redact(result)
        if call.kind == "llm" and isinstance(result, dict):
            usage = result.get("usage") or {}
            step.input_tokens = usage.get("input_tokens")
            step.output_tokens = usage.get("output_tokens")
        self._append(step)
        return result

    def _append(self, step: Step) -> None:
        self.steps.append(step)
        self._save_step(step)


@dataclass
class ReplaySession:
    recorded: list[Step]
    position: int = 0
    divergence: Divergence | None = field(default=None)

    def handle(self, call: Call) -> Any:
        if self.divergence:
            raise ReplayDiverged(self.divergence)
        number = self.position + 1
        call_input = redact(call.input)
        actual = {"kind": call.kind, "name": call.name, "input": call_input}
        if self.position == len(self.recorded):
            self.diverge(
                Divergence(
                    number, f"the recording ended, but the agent called {call.name}", None, actual
                )
            )
        step = self.recorded[self.position]
        expected = {"kind": step.kind, "name": step.name, "input": step.input}
        if (call.kind, call.name) != (step.kind, step.name):
            self.diverge(
                Divergence(
                    number,
                    f"expected {step.name}, but the agent called {call.name}",
                    expected,
                    actual,
                )
            )
        if request_hash(call.kind, call.name, call_input) != step.request_hash:
            self.diverge(
                Divergence(number, f"{step.name} was called with different input", expected, actual)
            )
        self.position += 1
        if step.error:
            raise rebuild_error(step.error)
        # A fresh copy, so an agent that edits the result cannot change the recording.
        return to_json_value(step.output, f"The recorded result of {step.name}")

    def diverge(self, divergence: Divergence) -> None:
        self.divergence = divergence
        raise ReplayDiverged(divergence)


def describe_error(error: BaseException) -> dict[str, str]:
    kind = type(error)
    return {
        "module": kind.__module__,
        "type": kind.__qualname__,
        "message": redact(str(error)),
    }


def rebuild_error(recorded: dict[str, str]) -> Exception:
    """Recreate a recorded exception so the agent's `except` clauses still match.

    Only modules that are already loaded are searched; nothing named in a recording is ever
    imported.
    """
    module, name, message = recorded["module"], recorded["type"], recorded["message"]
    kind = getattr(sys.modules.get(module), name, None)
    if not (isinstance(kind, type) and issubclass(kind, Exception)):
        return RecordedError(f"{name}: {message}")
    # Constructors differ between exception types, so skip them and keep only the message.
    stand_in = type(
        name,
        (kind,),
        {
            "__module__": module,
            "__init__": lambda self, text: Exception.__init__(self, text),
            "__str__": lambda self: message,
        },
    )
    return stand_in(message)


def _recorded(function: Callable, kind: str, effect: Effect | None) -> Callable:
    if (
        inspect.iscoroutinefunction(function)
        or inspect.isgeneratorfunction(function)
        or inspect.isasyncgenfunction(function)
    ):
        raise TypeError(
            f"{function.__name__} is async or a generator. Only ordinary functions can be "
            "recorded for now."
        )
    signature = inspect.signature(function)
    name = function.__name__

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if _session.get() is None and not _active_sessions:
            return function(*args, **kwargs)
        # A bad call raises TypeError here, before it counts as a step, in both modes.
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        call_input = to_json_value(dict(bound.arguments), f"The arguments of {name}")
        return _dispatch(Call(kind, name, effect, call_input, lambda: function(*args, **kwargs)))

    return wrapper


def record_llm(function: Callable) -> Callable:
    """Record a function that calls a language model.

    If it returns `{"usage": {"input_tokens": ..., "output_tokens": ...}}`, the counts are
    stored with the step.
    """
    return _recorded(function, "llm", None)


def record_tool(*, effect: Effect) -> Callable[[Callable], Callable]:
    """Record a tool. Use effect="write" if it changes anything outside the agent."""
    if effect not in ("read", "write"):
        raise ValueError('effect must be "read" or "write"')
    return lambda function: _recorded(function, "tool", effect)


def now() -> datetime:
    """The current UTC time, recorded. Use instead of datetime.now()."""
    value = _dispatch(Call("time", "now", None, {}, lambda: datetime.now(UTC).isoformat()))
    return datetime.fromisoformat(value)


def random() -> float:
    """A random number in [0, 1), recorded. Use instead of random.random()."""
    return _dispatch(Call("random", "random", None, {}, _random.random))
