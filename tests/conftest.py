import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import flight_recorder as afr
from flight_recorder import runner


def sqlite_url(tmp_path):
    return f"sqlite:///{tmp_path}/runs.db"


@pytest.fixture(params=["sqlite", "postgres"])
def store(request, tmp_path, worker_id):
    """Every storage test runs on both databases. PostgreSQL needs TEST_POSTGRES_URL."""
    if request.param == "sqlite":
        yield afr.Store(sqlite_url(tmp_path))
        return
    url = os.environ.get("TEST_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_POSTGRES_URL is not set")
    from sqlalchemy import create_engine, text

    # One schema per worker, so parallel tests do not see each other's tables.
    schema = f"afr_{worker_id}"
    admin = create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1))
    with admin.begin() as db:
        db.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        db.execute(text(f"CREATE SCHEMA {schema}"))
    store = afr.Store(f"{url}?options=-csearch_path%3D{schema}")
    yield store
    store.engine.dispose()
    admin.dispose()


@pytest.fixture(autouse=True)
def registered_agents():
    """Forget agents that a test registers."""
    before = dict(runner.AGENTS)
    yield
    runner.AGENTS.clear()
    runner.AGENTS.update(before)


@pytest.fixture
def run_python():
    def run(code: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-c", code], env=os.environ | env, capture_output=True, text=True
        )

    return run


@pytest.fixture
def ollama(monkeypatch, tmp_path):
    """Serves scripted messages in order and remembers each request."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            server.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if server.missing:
                self.send_error(404)
                return
            if server.answer:
                server.script = [server.answer(server.requests[-1])]
            if not server.script:
                self.send_error(500)
                return
            message = server.script.pop(0)
            body = json.dumps(
                {"message": message, "prompt_eval_count": 10, "eval_count": 5}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args): ...

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.script, server.requests, server.missing, server.answer = [], [], False, None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OLLAMA_HOST", f"127.0.0.1:{server.server_port}")
    monkeypatch.setenv("SHOP_LEDGER", str(tmp_path / "ledger.jsonl"))
    yield server
    server.shutdown()
    server.server_close()
