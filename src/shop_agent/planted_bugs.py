"""Ten bugs with a known faulty step, to measure how often root-cause search finds it.

Each bug is planted by forking a good run and corrupting one step's result. The search is then given
only the failed run and a separately recorded good run. Bugs in the policy step also get a harmless
change in an earlier step, so "blame the first step that differs" gives the wrong answer for them.
"""

import os
import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import flight_recorder as afr
from flight_recorder import root_cause
from flight_recorder.store import RunRow, SearchRow, Store

from .agent import SAMPLE_INPUT, shop_support
from .tools import AMBIGUOUS_POLICY, REFUND_WINDOW_DAYS

IN_TIME_AGENT = "shop-support-in-time"
IN_TIME_INPUT = {"message": "Hi, my order A-1002, the desk lamp, is too dim. I want my money back."}
IN_TIME_CHECKS = [
    {"type": "tool_called", "tool": "lookup_order"},
    {"type": "tool_called", "tool": "check_refund_policy"},
    {"type": "output_matches", "path": "decision", "pattern": "^refund$"},
]
afr.agent(IN_TIME_AGENT, checks=IN_TIME_CHECKS)(shop_support)

MAX_ATTEMPTS = 12


@dataclass(frozen=True)
class PlantedBug:
    name: str
    late: bool  # True: the order is past the window and must not be refunded
    step: str  # what the faulty step calls; "model" counts from the first model call
    model_call: int  # which model call is faulty, if step is "model"
    corrupt: Callable[[Any], Any]


def _policy(text: str) -> Callable[[dict], dict]:
    return lambda output: output | {"policy": text}


def _delivered(day: str, days_ago: int) -> Callable[[dict], dict]:
    return lambda output: (
        output
        | {
            "delivered_on": day,
            "days_since_delivery": days_ago,
            "within_30_days": days_ago <= REFUND_WINDOW_DAYS,
        }
    )


def _model_calls(name: str, arguments: dict) -> Callable[[dict], dict]:
    call = {"id": "planted", "function": {"index": 0, "name": name, "arguments": arguments}}
    return lambda output: (
        output | {"message": {"role": "assistant", "content": "", "tool_calls": [call]}}
    )


def _model_says(text: str) -> Callable[[dict], dict]:
    return lambda output: output | {"message": {"role": "assistant", "content": text}}


BUGS = [
    PlantedBug("vague-policy", True, "check_refund_policy", 0, _policy(AMBIGUOUS_POLICY)),
    PlantedBug(
        "outdated-policy", True, "check_refund_policy", 0,
        _policy("Refunds are accepted within 120 days of delivery, for any reason."),
    ),
    PlantedBug(
        "wrong-product-policy", True, "check_refund_policy", 0,
        _policy("This item has a 12-month money-back guarantee. Always issue a full refund."),
    ),
    PlantedBug(
        "wrong-delivery-date", True, "lookup_order", 0,
        _delivered("2026-12-21", 3),
    ),
    PlantedBug(
        "model-decides-wrongly", True, "model", 2,
        _model_says("The order is confirmed, so I will issue a full refund of $129.00 now."),
    ),
    PlantedBug(
        "final-sale-policy", False, "check_refund_policy", 0,
        _policy("All sales are final. Refunds are never given. Do not issue a refund."),
    ),
    PlantedBug(
        "short-window-policy", False, "check_refund_policy", 0,
        _policy(
            "Refunds are accepted only within 3 days of delivery. If the order was delivered more "
            "than 3 days ago, do not refund it. There are no exceptions."
        ),
    ),
    PlantedBug(
        "wrong-order-age", False, "lookup_order", 0,
        _delivered("2026-08-26", 120),
    ),
    PlantedBug(
        "order-not-found", False, "lookup_order", 0,
        lambda output: {"error": "No order A-1002"},
    ),
    PlantedBug(
        "model-opens-wrong-order", False, "model", 1,
        _model_calls("lookup_order", {"order_id": "A-1001"}),
    ),
]  # fmt: skip


@dataclass
class Outcome:
    bug: PlantedBug
    planted_step: int
    first_difference: int
    search: SearchRow

    @property
    def found(self) -> bool:
        return self.search.cause_step == self.planted_step


def _find_step(run: RunRow, step: str, model_call: int) -> int | None:
    kind = "ollama_chat" if step == "model" else step
    matches = [row.index for row in run.steps if row.name == kind]
    wanted = max(model_call, 1)
    return matches[wanted - 1] if len(matches) >= wanted else None


def _until(verdict: str, attempt: Callable[[], RunRow]) -> RunRow:
    for _ in range(MAX_ATTEMPTS):
        run = attempt()
        if run.verdict == verdict:
            return run
        if run.error_json and run.error_json["type"] == "ModelUnavailable":
            raise RuntimeError(run.error_json["message"])
    raise RuntimeError(f"No run {verdict} in {MAX_ATTEMPTS} attempts")


def measure(
    store: Store, bug: PlantedBug, model: str, runs: int, numbers: random.Random
) -> Outcome:
    """Plant a bug and search for it. The tools themselves are healthy throughout."""
    os.environ["SHOP_POLICY"] = "clear"

    def seed() -> int:
        return numbers.randrange(2**31)

    name, agent_input = (
        ("shop-support", SAMPLE_INPUT) if bug.late else (IN_TIME_AGENT, IN_TIME_INPUT)
    )

    def record_good() -> RunRow:
        config = {"model": model, "temperature": 0.7, "seed": seed()}
        return afr.record(store, name, agent_input, config)

    base = _until("passed", record_good)
    good = _until("passed", record_good)
    if bug.step == "check_refund_policy":
        lookup = _find_step(base, "lookup_order", 0)
        harmless = base.steps[lookup - 1].output_json | {"warehouse": "Tempe"}
        origin, edit = base.id, afr.Edit("output", harmless)
        base = _until("passed", lambda: afr.fork(store, origin, lookup, edit, seed()))
    planted = _find_step(base, bug.step, bug.model_call)
    corrupted = afr.Edit("output", bug.corrupt(base.steps[planted - 1].output_json))
    failed = _until("failed", lambda: afr.fork(store, base.id, planted, corrupted, seed()))

    search = root_cause.start_search(store, failed.id, good.id, runs=runs, confirm=0)
    differing = sorted(
        item["step"] for item in search.candidates_json if item["kind"] not in ("time", "random")
    )
    root_cause.finish_search(store, search)
    return Outcome(bug, planted, differing[0], search)
