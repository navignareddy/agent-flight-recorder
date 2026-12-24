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

from .recorder import Edit
from .runner import AGENTS, prepare_fork, replay
from .store import RunRow, Store, as_utc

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


def create_app(store: Store) -> FastAPI:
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

    def load_with_agent(run_id: str) -> RunRow:
        run = load(run_id)
        if run.agent_name not in AGENTS:
            raise HTTPException(
                409,
                f"The agent {run.agent_name} is not loaded. Start the server with "
                "--app and the module that contains it.",
            )
        return run

    @app.post("/api/runs/{run_id}/replay")
    def replay_run(run_id: str) -> dict:
        load_with_agent(run_id)
        try:
            return run_details(store, replay(store, run_id))
        except ValueError as problem:
            raise HTTPException(409, str(problem)) from None

    @app.post("/api/runs/{run_id}/fork", status_code=202)
    def fork_run(run_id: str, request: ForkRequest) -> dict:
        """Start a fork and answer at once. The model can take a while, so the page follows it."""
        load_with_agent(run_id)
        edit = Edit(request.edit.field, request.edit.value) if request.edit else None
        try:
            pending = prepare_fork(store, run_id, request.step, edit)
        except ValueError as problem:
            raise HTTPException(409, str(problem)) from None
        threading.Thread(target=pending.finish, daemon=True).start()
        return {"id": pending.run_id}

    @app.post("/api/sample")
    def load_sample() -> dict:
        sample = resources.files("shop_agent") / "samples" / "promised_refund.json"
        return {"id": store.import_run(json.loads(sample.read_text()))}

    app.mount("/", StaticFiles(directory=WEB_FOLDER, html=True), name="web")
    return app


def serve(store: Store, port: int, open_browser: bool) -> None:
    store.close_abandoned_forks()
    url = f"http://localhost:{port}"
    print(f"Agent Flight Recorder is at {url}  (press Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1, webbrowser.open, [url]).start()
    uvicorn.run(create_app(store), host="127.0.0.1", port=port, log_level="warning")
