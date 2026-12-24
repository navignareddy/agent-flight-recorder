"""Decorators that route an agent's outside calls through a recording or a replay.

A session is recording (run the call, save the result), replaying (never run the call, answer
from the recording) or forking (replay up to one step, change it, then run live). With no
session active the decorated functions behave like ordinary functions.
"""

import functools
import inspect
import random as _random
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from .canonical import request_hash, to_json_value
from .redact import redact

Effect = Literal["read", "write"]
# Where a step's result came from. A fork mixes all four: "recorded" steps were reused from the
# original run, one was "edited", and later ones ran "live" or, for write tools, were "simulated".
Source = Literal["recorded", "edited", "live", "simulated"]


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
    source: Source = "live"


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
    # For forks: call the function, or its stand-in, with input that was changed.
    run_with: Callable[[Any], Any] | None = None
    simulate: Callable[[Any], Any] | None = None
    seed_path: tuple[str, ...] = ()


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


def perform(
    call: Call,
    index: int,
    save_step: Callable[[Step], None],
    *,
    used_input: Any = None,
    source: Source = "live",
) -> Any:
    """Run a call for real, or its stand-in, and save the step.

    `used_input` replaces what the agent asked for. The hash always covers what the agent asked
    for, because that is what it will ask again when this run is replayed.
    """
    asked = redact(call.input)
    step = Step(
        index=index,
        kind=call.kind,
        name=call.name,
        effect=call.effect,
        input=asked if used_input is None else redact(used_input),
        request_hash=request_hash(call.kind, call.name, asked),
        source=source,
    )
    started = time.perf_counter()
    try:
        if source == "simulated":
            result = call.simulate(call.input if used_input is None else used_input)
        elif used_input is not None:
            result = call.run_with(used_input)
        else:
            result = call.run()
        step.latency_ms = (time.perf_counter() - started) * 1000
        result = to_json_value(result, f"The result of {call.name}")
    except Exception as error:
        step.latency_ms = step.latency_ms or (time.perf_counter() - started) * 1000
        step.error = describe_error(error)
        save_step(step)
        raise
    step.output = redact(result)
    if call.kind == "llm" and isinstance(result, dict):
        usage = result.get("usage") or {}
        step.input_tokens = usage.get("input_tokens")
        step.output_tokens = usage.get("output_tokens")
    save_step(step)
    return result


class RecordSession:
    def __init__(self, save_step: Callable[[Step], None]):
        self._save_step = save_step
        self.steps: list[Step] = []

    def handle(self, call: Call) -> Any:
        return perform(call, len(self.steps) + 1, self._append)

    def _append(self, step: Step) -> None:
        self.steps.append(step)
        self._save_step(step)


@dataclass
class ReplaySession:
    recorded: list[Step]
    position: int = 0
    divergence: Divergence | None = field(default=None)

    def handle(self, call: Call) -> Any:
        return answer(self.match(call))

    def match(self, call: Call) -> Step:
        """Return the recorded step for this call, or stop if the call is a different one."""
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
        return step

    def diverge(self, divergence: Divergence) -> None:
        self.divergence = divergence
        raise ReplayDiverged(divergence)


def answer(step: Step) -> Any:
    """Give the agent a step's saved result."""
    if step.error:
        raise rebuild_error(step.error)
    # A fresh copy, so an agent that edits the result cannot change the recording.
    return to_json_value(step.output, f"The recorded result of {step.name}")


@dataclass
class Edit:
    """A change to one step: either what it returned, or what it was asked."""

    field: Literal["output", "input"]
    value: Any


class ForkSession:
    """Replay up to `fork_step`, apply the edit there, then run live.

    Write tools never run. Live model calls use `seed`, so that repeated forks can differ. The
    clock carries on from the original run by `clock_offset`, so a fork made weeks later does not
    see a sudden jump in time. With `fork_step` 0 nothing is reused and the whole run is live.
    """

    def __init__(
        self,
        recorded: list[Step],
        fork_step: int,
        edit: Edit | None,
        seed: int,
        clock_offset: timedelta,
        save_step: Callable[[Step], None],
    ):
        self._prefix = ReplaySession(recorded)
        self._fork_step = fork_step
        self._edit = edit
        self._seed = seed
        self._save_step = save_step
        self.clock_offset = clock_offset
        self.steps: list[Step] = []

    @property
    def divergence(self) -> Divergence | None:
        return self._prefix.divergence

    def handle(self, call: Call) -> Any:
        index = len(self.steps) + 1
        used_input = None
        if index <= self._fork_step or self.divergence:
            # The step being changed must also match, or the edit would land on something else.
            step = self._prefix.match(call)
            if index < self._fork_step:
                return self._reuse(step, source="recorded")
            if self._edit and self._edit.field == "output":
                return self._reuse(
                    step,
                    source="edited",
                    output=self._edit.value,
                    error=None,
                    latency_ms=0.0,
                    input_tokens=None,
                    output_tokens=None,
                )
            if self._edit:
                used_input = self._edit.value
        if call.effect == "write":
            source = "simulated"
        else:
            source = "live" if used_input is None else "edited"
        if call.seed_path:
            asked = call.input if used_input is None else used_input
            used_input = _replace_at(asked, call.seed_path, self._seed)
        return perform(call, index, self._append, used_input=used_input, source=source)

    def _reuse(self, step: Step, **changes: Any) -> Any:
        reused = replace(step, **changes)
        self._append(reused)
        return answer(reused)

    def _append(self, step: Step) -> None:
        self.steps.append(step)
        self._save_step(step)


def _replace_at(value: Any, path: tuple[str, ...], new: Any) -> Any:
    """Copy nested dicts with one value replaced. Paths that do not exist are left alone."""
    if not path:
        return new
    if not isinstance(value, dict) or path[0] not in value:
        return value
    return value | {path[0]: _replace_at(value[path[0]], path[1:], new)}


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


def _recorded(
    function: Callable,
    kind: str,
    effect: Effect | None,
    simulate: Callable | None = None,
    seed: str | None = None,
) -> Callable:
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

    def call_with(target: Callable, arguments: dict) -> Any:
        bound = inspect.BoundArguments(signature, OrderedDict(arguments))
        return target(*bound.args, **bound.kwargs)

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if _session.get() is None and not _active_sessions:
            return function(*args, **kwargs)
        # A bad call raises TypeError here, before it counts as a step, in every mode.
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        call_input = to_json_value(dict(bound.arguments), f"The arguments of {name}")
        return _dispatch(
            Call(
                kind,
                name,
                effect,
                call_input,
                run=lambda: function(*args, **kwargs),
                run_with=lambda arguments: call_with(function, arguments),
                simulate=lambda arguments: call_with(simulate or _simulated, arguments),
                seed_path=tuple(seed.split(".")) if seed else (),
            )
        )

    return wrapper


def _simulated(*args: Any, **kwargs: Any) -> dict[str, bool]:
    return {"ok": True, "simulated": True}


def record_llm(function: Callable | None = None, *, seed: str | None = None) -> Callable:
    """Record a function that calls a language model.

    `seed` says where the random seed is among the arguments, for example "options.seed". Forks
    change it so that repeated forks can give different answers. If the function returns
    `{"usage": {"input_tokens": ..., "output_tokens": ...}}`, the counts are stored too.
    """
    if function is None:
        return lambda function: _recorded(function, "llm", None, seed=seed)
    return _recorded(function, "llm", None, seed=seed)


def record_tool(*, effect: Effect, simulate: Callable | None = None) -> Callable:
    """Record a tool. Use effect="write" if it changes anything outside the agent.

    Forks never run a write tool. They call `simulate` with the same arguments, or return
    `{"ok": True, "simulated": True}` if there is none.
    """
    if effect not in ("read", "write"):
        raise ValueError('effect must be "read" or "write"')
    if simulate and effect != "write":
        raise ValueError("Only write tools can be simulated")
    return lambda function: _recorded(function, "tool", effect, simulate=simulate)


def _clock() -> str:
    offset = getattr(_session.get(), "clock_offset", timedelta())
    return (datetime.now(UTC) + offset).isoformat()


def now() -> datetime:
    """The current UTC time, recorded. Use instead of datetime.now()."""
    return datetime.fromisoformat(_dispatch(Call("time", "now", None, {}, _clock)))


def random() -> float:
    """A random number in [0, 1), recorded. Use instead of random.random()."""
    return _dispatch(Call("random", "random", None, {}, _random.random))
