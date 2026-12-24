"""Local web server: a small JSON API and the built web screens."""

import json
import threading
import webbrowser
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import root_cause, saved_tests
from .recorder import Edit
from .runner import AGENTS, prepare_fork, replay
from .saved_tests import SavedTest
from .stats import likely_range
from .store import ResultRow, RunRow, SearchRow, Store, as_utc

WEB_FOLDER = Path(__file__).parent / "web"
LOCAL_HOSTS = ["localhost", "127.0.0.1"]
LIST_LIMIT = 500


def run_summary(run: RunRow, step_count: int) -> dict[str, Any]:
    return {
        "id": run.id,
        "agent_name": run.agent_name,
        "mode": run.mode,
        "status": run.status,
        "verdict": run.verdict,
        "parent_run_id": run.parent_run_id,
        "input": run.input_json,
        "created_at": as_utc(run.created_at).isoformat(),
        "duration_ms": run.duration_ms,
        "step_count": step_count,
        "fork": run.fork_json,
    }


def run_details(store: Store, run: RunRow) -> dict[str, Any]:
    """Everything the flight deck shows. A replay has no steps of its own, so it borrows its
    original's."""
    original = store.get_run(run.parent_run_id) if run.mode == "replay" else run
    return run_summary(run, len(original.steps)) | {
        "code_version": run.code_version,
        "config": run.config_json,
        "checks": run.checks_json,
        "failed_checks": run.failed_checks_json,
        "output": run.output_json,
        "error": run.error_json,
        "divergence": run.divergence_json,
        "searches": [
            {"id": search.id, "status": search.status, "cause_step": search.cause_step}
            for search in store.list_searches(original.id)
        ],
        "forks": [run_summary(fork, 0) for fork in store.list_forks(original.id)],
        "original": {
            "code_version": original.code_version,
            "duration_ms": original.duration_ms,
            "output": original.output_json,
            "error": original.error_json,
        },
        "steps": [
            {
                "index": step.index,
                "kind": step.kind,
                "name": step.name,
                "effect": step.effect,
                "input": step.input_json,
                "output": step.output_json,
                "error": step.error_json,
                "latency_ms": step.latency_ms,
                "input_tokens": step.input_tokens,
                "output_tokens": step.output_tokens,
                "source": step.source,
            }
            for step in original.steps
        ],
    }


class EditRequest(BaseModel):
    field: Literal["output", "input"]
    value: Any


class ForkRequest(BaseModel):
    step: int
    edit: EditRequest | None = None


class SaveTestRequest(BaseModel):
    name: str
    runs: int
    required_pass_rate: float


class CheckRequest(BaseModel):
    live: bool


def result_summary(store: Store, result: ResultRow) -> dict[str, Any]:
    low, high = likely_range(result.passes, result.runs)
    return {
        "id": result.id,
        "live": result.live,
        "outcome": result.outcome,
        "message": result.message,
        "passes": result.passes,
        "finished_runs": len(result.run_ids_json),
        "runs": result.runs,
        "required_pass_rate": result.required_pass_rate,
        "likely_range": [low, high],
        "run_ids": result.run_ids_json,
        "passing_run_id": saved_tests.passing_run(store, result) if result.live else None,
        "commit_sha": result.commit_sha,
        "created_at": as_utc(result.created_at).isoformat(),
    }


class SearchRequest(BaseModel):
    good_run_id: str | None = None
    runs: int = root_cause.DEFAULT_RUNS
    confirm: int = root_cause.DEFAULT_CONFIRM


def search_details(search: SearchRow) -> dict[str, Any]:
    def tally(counts: dict) -> dict:
        return counts | {"likely_range": likely_range(counts["passes"], counts["runs"])}

    groups = ("swapped", "kept", "confirm_swapped", "confirm_kept")
    return {
        "id": search.id,
        "run_id": search.run_id,
        "good_run_id": search.good_run_id,
        "status": search.status,
        "cause_step": search.cause_step,
        "conclusion": root_cause.describe(search),
        "runs": search.runs,
        "confirm": search.confirm,
        "candidates": [
            item | {group: tally(item[group]) for group in groups}
            for item in search.candidates_json
        ],
        "created_at": as_utc(search.created_at).isoformat(),
    }


def create_app(store: Store, tests_folder: Path = saved_tests.DEFAULT_FOLDER) -> FastAPI:
    app = FastAPI(title="Agent Flight Recorder")
    # The server has no login, so only pages it served itself may use it. Checking Host stops a
    # website from reaching it under another name; checking Origin stops cross-site requests.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != f"http://{request.headers.get('host')}":
            return JSONResponse({"detail": "Requests from other sites are refused."}, 403)
        return await call_next(request)

    def load(run_id: str) -> RunRow:
        try:
            return store.get_run(run_id)
        except KeyError:
            raise HTTPException(404, f"There is no run called {run_id}.") from None

    @app.get("/api/runs")
    def list_runs() -> list[dict]:
        runs = store.list_runs(LIST_LIMIT)
        # A replay is as long as the run it replays.
        source = {run.id: run.parent_run_id or run.id for run in runs}
        counts = store.count_steps(list(set(source.values())))
        return [run_summary(run, counts.get(source[run.id], 0)) for run in runs]

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        return run_details(store, load(run_id))

    def require_agent(name: str) -> None:
        if name not in AGENTS:
            raise HTTPException(
                409,
                f"The agent {name} is not loaded. Start the server with "
                "--app and the module that contains it.",
            )

    @app.post("/api/runs/{run_id}/replay")
    def replay_run(run_id: str) -> dict:
        require_agent(load(run_id).agent_name)
        try:
            return run_details(store, replay(store, run_id))
        except ValueError as problem:
            raise HTTPException(409, str(problem)) from None

    @app.post("/api/runs/{run_id}/fork", status_code=202)
    def fork_run(run_id: str, request: ForkRequest) -> dict:
        """Start a fork and answer at once. The model can take a while, so the page follows it."""
        require_agent(load(run_id).agent_name)
        edit = Edit(request.edit.field, request.edit.value) if request.edit else None
        try:
            pending = prepare_fork(store, run_id, request.step, edit)
        except ValueError as problem:
            raise HTTPException(409, str(problem)) from None
        threading.Thread(target=pending.finish, daemon=True).start()
        return {"id": pending.run_id}

    def test_summary(test: SavedTest) -> dict:
        return {
            "name": test.name,
            "agent_name": test.agent_name,
            "runs": test.runs,
            "required_pass_rate": test.required_pass_rate,
            "recording_passes": test.recording_passes,
            "step": (test.recording["run"]["fork_json"] or {}).get("step"),
            "results": [result_summary(store, result) for result in store.list_results(test.name)],
        }

    def load_test(name: str) -> SavedTest:
        try:
            return saved_tests.load_test(tests_folder, name)
        except KeyError:
            raise HTTPException(404, f"There is no test called {name}.") from None

    stops: dict[str, threading.Event] = {}

    def load_search(search_id: str) -> SearchRow:
        try:
            return store.get_search(search_id)
        except KeyError:
            raise HTTPException(404, f"There is no search called {search_id}.") from None

    @app.post("/api/runs/{run_id}/root-cause", status_code=202)
    def find_root_cause(run_id: str, request: SearchRequest) -> dict:
        require_agent(load(run_id).agent_name)
        if request.good_run_id:
            load(request.good_run_id)
        try:
            search = root_cause.start_search(
                store, run_id, request.good_run_id, request.runs, request.confirm
            )
        except ValueError as problem:
            raise HTTPException(409, str(problem)) from None
        stops[search.id] = threading.Event()
        details = search_details(search)
        threading.Thread(
            target=root_cause.finish_search, args=(store, search, stops[search.id]), daemon=True
        ).start()
        return details

    @app.get("/api/searches/{search_id}")
    def get_search(search_id: str) -> dict:
        return search_details(load_search(search_id))

    @app.post("/api/searches/{search_id}/stop", status_code=202)
    def stop_search(search_id: str) -> None:
        """Ask a search to stop. The fork it is on finishes first."""
        load_search(search_id)
        if search_id in stops:
            stops[search_id].set()

    @app.get("/api/tests")
    def list_tests() -> list[dict]:
        return [test_summary(test) for test in saved_tests.load_tests(tests_folder)]

    @app.post("/api/runs/{run_id}/tests", status_code=201)
    def save_test(run_id: str, request: SaveTestRequest) -> dict:
        load(run_id)
        try:
            return test_summary(
                saved_tests.save_test(
                    store,
                    tests_folder,
                    run_id,
                    request.name,
                    request.runs,
                    request.required_pass_rate,
                )
            )
        except ValueError as problem:
            raise HTTPException(409, str(problem)) from None

    @app.post("/api/tests/{name}/check", status_code=202)
    def check_test(name: str, request: CheckRequest) -> dict:
        """The quick check answers at once. A live check carries on in the background."""
        test = load_test(name)
        require_agent(test.agent_name)
        if not request.live:
            return result_summary(store, saved_tests.quick_check(store, test))
        if any(result.outcome == "running" for result in store.list_results(name)):
            raise HTTPException(409, "A live check of this test is already running.")
        result = saved_tests.start_live_check(store, test)
        summary = result_summary(store, result)
        threading.Thread(
            target=saved_tests.finish_live_check, args=(store, test, result), daemon=True
        ).start()
        return summary

    @app.post("/api/tests/{name}/recording/{run_id}")
    def update_recording(name: str, run_id: str) -> dict:
        test = load_test(name)
        load(run_id)
        try:
            saved_tests.update_recording(store, tests_folder, test, run_id)
        except ValueError as problem:
            raise HTTPException(409, str(problem)) from None
        return test_summary(test)

    @app.post("/api/sample")
    def load_sample() -> dict:
        """Load a failed run, and a good one so that root-cause search has something to compare."""
        samples = resources.files("shop_agent") / "samples"
        store.import_run(json.loads((samples / "declined_refund.json").read_text()))
        failed = json.loads((samples / "promised_refund.json").read_text())
        return {"id": store.import_run(failed)}

    app.mount("/", StaticFiles(directory=WEB_FOLDER, html=True), name="web")
    return app


def serve(store: Store, tests_folder: Path, port: int, open_browser: bool) -> None:
    store.close_abandoned_work()
    url = f"http://localhost:{port}"
    print(f"Agent Flight Recorder is at {url}  (press Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1, webbrowser.open, [url]).start()
    uvicorn.run(create_app(store, tests_folder), host="127.0.0.1", port=port, log_level="warning")
