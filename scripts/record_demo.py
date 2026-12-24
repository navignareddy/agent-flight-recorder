"""Record what the online demo shows, with a real model, and save it as web/demo/answers.json.

The online demo has no server. It looks up each request the screens make in this file, which holds
the real server's answers. Takes about 30 minutes on a laptop:

uv run --extra dev python scripts/record_demo.py
"""

import json
import os
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

import flight_recorder as afr
from flight_recorder import root_cause, saved_tests
from flight_recorder.server import create_app
from shop_agent import agent
from shop_agent.tools import CLEAR_POLICY

ROOT = Path(__file__).parent.parent
POLICY_STEP = 5


def record(store: afr.Store, client: TestClient) -> dict:
    """Fill the store, and return the answers to the buttons that work in the demo."""
    sample = client.post("/api/sample").json()["id"]
    policy = store.get_run(sample).steps[POLICY_STEP - 1].output_json

    prompt = agent.SYSTEM_PROMPT
    agent.SYSTEM_PROMPT = prompt + " Be brief."
    afr.replay(store, sample)
    agent.SYSTEM_PROMPT = prompt

    afr.fork(store, sample, POLICY_STEP + 1)
    fixed = afr.Edit("output", policy | {"policy": CLEAR_POLICY})
    afr.fork(store, sample, POLICY_STEP, fixed)

    test = saved_tests.load_test(ROOT / "flight_tests", "late-refund")
    for setting in ("vague", "clear"):
        os.environ["SHOP_POLICY"] = setting
        saved_tests.finish_live_check(store, test, saved_tests.start_live_check(store, test))
    del os.environ["SHOP_POLICY"]
    saved_tests.quick_check(store, test)

    search = root_cause.start_search(store, sample)
    root_cause.finish_search(store, search)
    print(root_cause.describe(search))
    replayed = client.post(f"/api/runs/{sample}/replay").json()
    return {
        "POST /sample": {"id": sample},
        f"POST /runs/{sample}/replay": replayed,
        f"POST /runs/{sample}/root-cause": client.get(f"/api/searches/{search.id}").json(),
    }


def main() -> None:
    os.environ.pop("SHOP_POLICY", None)
    with tempfile.TemporaryDirectory() as folder:
        store = afr.Store(f"sqlite:///{folder}/demo.db")
        client = TestClient(create_app(store, ROOT / "flight_tests"), base_url="http://localhost")
        answers = record(store, client)

        def save(path: str) -> dict | list:
            answers[path] = client.get(f"/api{path}").raise_for_status().json()
            return answers[path]

        # The search's own runs are only counted on its page, so they are left out.
        answers["/runs"] = [run for run in save("/runs") if run["mode"] != "search"]
        for run in answers["/runs"]:
            details = save(f"/runs/{run['id']}")
            for search in details["searches"]:
                save(f"/searches/{search['id']}")
        save("/tests")
    path = ROOT / "web" / "demo" / "answers.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(answers, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"Saved {len(answers)} answers, {path.stat().st_size // 1024} KB, to {path}")


if __name__ == "__main__":
    main()
