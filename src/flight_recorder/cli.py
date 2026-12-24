"""Command line: record, replay, fork, list and show runs, or open the web screens."""

import argparse
import importlib
import json
import os
import secrets
import sys

from .recorder import Edit
from .runner import AGENTS, fork, record, replay
from .server import serve
from .store import DEFAULT_URL, RunRow, Store


def _summary(run: RunRow) -> str:
    parts = [run.id, run.mode, run.status.upper()]
    if run.verdict:
        parts.append(run.verdict.upper())
    if run.duration_ms is not None:
        parts.append(f"{run.duration_ms:.0f} ms")
    return "  ".join(parts)


def _shorten(value: object, width: int = 110) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= width else text[: width - 3] + "..."


def _print_run(run: RunRow) -> None:
    print(_summary(run))
    for step in run.steps:
        label = f"{step.kind} ({step.effect})" if step.effect else step.kind
        source = "" if step.source == "live" else f"  [{step.source}]"
        print(f"  {step.index:>2}  {label:<13} {step.name}  {step.latency_ms:.0f} ms{source}")
        if step.kind == "tool":
            print(f"        in   {_shorten(step.input_json)}")
        if step.error_json:
            print(f"        error {step.error_json['type']}: {step.error_json['message']}")
        else:
            output = step.output_json
            if step.kind == "llm" and isinstance(output, dict):
                output = output.get("message", output)
            print(f"        out  {_shorten(output)}")
    if run.output_json is not None:
        print(f"  Result: {_shorten(run.output_json, 400)}")
    if run.error_json:
        print(f"  Error: {run.error_json['type']}: {run.error_json['message']}")
    for check in run.failed_checks_json or []:
        print(f"  Failed check: {json.dumps(check)}")
    if run.divergence_json:
        divergence = run.divergence_json
        print(f"  Diverged at step {divergence['step']}: {divergence['reason']}")
        for side in ("expected", "actual"):
            print(f"    {side:<8} {_shorten(divergence[side], 300)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="afr", description=__doc__)
    parser.add_argument(
        "--db",
        default=os.environ.get("DATABASE_URL", DEFAULT_URL),
        help="database URL (default: DATABASE_URL, or a SQLite file in .afr/)",
    )
    parser.add_argument(
        "--app", default="shop_agent.agent", help="module that registers your agents"
    )
    commands = parser.add_subparsers(dest="command", required=True)

    record_command = commands.add_parser("record", help="run an agent and record it")
    record_command.add_argument("--agent", default="shop-support")
    record_command.add_argument("--input", help="input as JSON (default: the app's SAMPLE_INPUT)")
    record_command.add_argument("--model", default=os.environ.get("AFR_MODEL", "qwen3:1.7b"))
    record_command.add_argument("--temperature", type=float, default=0.7)
    record_command.add_argument("--seed", type=int, help="model seed (default: a random one)")
    record_command.add_argument(
        "--until-failed",
        type=int,
        metavar="N",
        default=1,
        help="keep recording until a run fails, up to N runs",
    )

    replay_command = commands.add_parser("replay", help="replay a recorded run")
    replay_command.add_argument("run_id")
    fork_command = commands.add_parser("fork", help="change one step and run live from there")
    fork_command.add_argument("run_id")
    fork_command.add_argument("--step", type=int, required=True)
    change = fork_command.add_mutually_exclusive_group()
    change.add_argument("--output", type=json.loads, help="what the step returns, as JSON")
    change.add_argument("--input", type=json.loads, help="what the step is asked, as JSON")
    show_command = commands.add_parser("show", help="print a run step by step")
    show_command.add_argument("run_id")
    list_command = commands.add_parser("list", help="list recent runs")
    list_command.add_argument("--limit", type=int, default=20)
    serve_command = commands.add_parser("serve", help="open the web screens")
    serve_command.add_argument("--port", type=int, default=4747)
    serve_command.add_argument("--no-open", action="store_true", help="do not open a browser")
    args = parser.parse_args(argv)

    if args.command == "record" and args.until_failed > 1 and args.seed is not None:
        parser.error("--until-failed needs a new seed for each run, so leave out --seed")

    app = importlib.import_module(args.app)
    store = Store(args.db)
    try:
        if args.command == "serve":
            serve(store, args.port, open_browser=not args.no_open)
            return 0
        if args.command == "list":
            for run in store.list_runs(args.limit):
                print(f"{run.created_at:%Y-%m-%d %H:%M}  {run.agent_name}  {_summary(run)}")
            return 0
        if args.command == "show":
            _print_run(store.get_run(args.run_id))
            return 0
        if args.command == "replay":
            run = replay(store, args.run_id)
            _print_run(run)
            return 0 if run.status != "diverged" else 1
        if args.command == "fork":
            edit = None
            if args.output is not None:
                edit = Edit("output", args.output)
            elif args.input is not None:
                edit = Edit("input", args.input)
            run = fork(store, args.run_id, args.step, edit)
            _print_run(run)
            return 0 if run.status != "diverged" else 1

        if args.agent not in AGENTS:
            print(f"{args.app} has no agent called {args.agent}.", file=sys.stderr)
            return 2
        agent_input = json.loads(args.input) if args.input else app.SAMPLE_INPUT
        for attempt in range(1, args.until_failed + 1):
            seed = args.seed if args.seed is not None else secrets.randbelow(2**31)
            config = {"model": args.model, "temperature": args.temperature, "seed": seed}
            run = record(store, args.agent, agent_input, config)
            if args.until_failed > 1:
                print(f"attempt {attempt}: {_summary(run)}")
            if run.verdict == "failed":
                break
        _print_run(run)
        return 0
    except KeyError as missing:
        print(f"No run or agent called {missing.args[0]}.", file=sys.stderr)
        return 2
    except ValueError as problem:
        print(problem, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
