"""Measure the recorder with tools that do nothing, so only its own cost is counted."""

import statistics
import sys
import tempfile
import time

import flight_recorder as afr

STEPS = 50
RUNS = 20


@afr.record_tool(effect="read")
def nothing(number):
    return {"number": number, "text": "x" * 1000}


@afr.agent("measure")
def measure(input, config):
    started = time.perf_counter()
    for number in range(STEPS):
        nothing(number)
    # The timing goes out through config, because results must be the same on replay.
    config["timings"].append((time.perf_counter() - started) * 1000 / STEPS)


def main() -> None:
    function = afr.runner.AGENTS["measure"].function
    with tempfile.TemporaryDirectory() as folder:
        store = afr.Store(sys.argv[1] if len(sys.argv) > 1 else f"sqlite:///{folder}/runs.db")
        plain = {"timings": []}
        for _ in range(RUNS):
            function(None, plain)
        whole_runs = []
        for _ in range(RUNS):
            run = afr.record(store, "measure", None, {"timings": []})
            whole_runs.append(run.duration_ms / STEPS)
        replays = [afr.replay(store, run.id) for _ in range(100)]
        matched = sum(replay.status == "completed" for replay in replays)
        print(f"Unrecorded call: {statistics.median(plain['timings']):.4f} ms")
        print(f"Recorded call:   {statistics.median(whole_runs):.2f} ms (median of {RUNS} runs)")
        print(
            f"Replayed call:   {statistics.median(r.duration_ms for r in replays) / STEPS:.3f} ms"
        )
        print(f"Replays that matched: {matched} of {len(replays)}")


if __name__ == "__main__":
    main()
