import json
import time

import pytest
from fastapi.testclient import TestClient

import flight_recorder as afr
from flight_recorder.server import create_app
from shop_agent import agent


@pytest.fixture
def client(store, tmp_path):
    return TestClient(create_app(store, tmp_path / "flight_tests"), base_url="http://localhost")


def test_sample_loads_once_and_still_replays_exactly(client):
    """If this fails after a change to the demo agent, record a new sample."""
    assert client.get("/api/runs").json() == []
    sample = client.post("/api/sample").json()["id"]
    assert client.post("/api/sample").json()["id"] == sample
    [listed] = client.get("/api/runs").json()
    assert (listed["verdict"], listed["step_count"]) == ("failed", 8)
    assert listed["created_at"].endswith("+00:00")

    replayed = client.post(f"/api/runs/{sample}/replay").json()
    assert (replayed["status"], replayed["verdict"]) == ("completed", "failed")
    assert replayed["output"]["decision"] == "refund"
    assert len(replayed["steps"]) == 8
    counts = {run["mode"]: run["step_count"] for run in client.get("/api/runs").json()}
    assert counts == {"record": 8, "replay": 8}


def test_a_changed_agent_is_reported(client, monkeypatch):
    sample = client.post("/api/sample").json()["id"]
    monkeypatch.setattr(agent, "SYSTEM_PROMPT", "Something else")
    replayed = client.post(f"/api/runs/{sample}/replay").json()
    assert replayed["status"] == "diverged"
    assert replayed["divergence"]["step"] == 3


def test_an_exported_run_survives_the_round_trip(store, tmp_path):
    @afr.agent("counts")
    def counts(input, config):
        return afr.random()

    run = afr.record(store, "counts", {"a": 1}, {})
    exported = json.loads(json.dumps(store.export_run(run.id)))
    other = afr.Store(f"sqlite:///{tmp_path}/other.db")
    assert other.import_run(exported) == run.id
    assert afr.replay(other, run.id).output_json == run.output_json


def test_problems_get_plain_messages(client, store):
    assert client.get("/api/runs/nope").status_code == 404
    assert "no run called nope" in client.post("/api/runs/nope/replay").json()["detail"]
    sample = client.post("/api/sample").json()["id"]
    replayed = client.post(f"/api/runs/{sample}/replay").json()["id"]
    again = client.post(f"/api/runs/{replayed}/replay")
    assert again.status_code == 409
    assert "is a replay" in again.json()["detail"]

    del afr.runner.AGENTS["shop-support"]
    missing = client.post(f"/api/runs/{sample}/replay")
    assert missing.status_code == 409
    assert "not loaded" in missing.json()["detail"]


def test_other_websites_are_refused(client):
    from_elsewhere = {"origin": "https://evil.example"}
    assert client.post("/api/sample", headers=from_elsewhere).status_code == 403
    assert client.get("/api/runs", headers={"host": "evil.example"}).status_code == 400
    assert client.post("/api/sample", headers={"origin": "http://localhost"}).status_code == 200


def test_forking_over_http(client, store, ollama):
    sample = client.post("/api/sample").json()["id"]
    ollama.script = [
        {"role": "assistant", "content": "No."},
        {"role": "assistant", "content": '{"reply": "Sorry", "decision": "no_refund"}'},
    ]
    edit = {"field": "output", "value": {"order_id": "A-1001", "policy": "No refunds."}}
    started = client.post(f"/api/runs/{sample}/fork", json={"step": 6, "edit": edit})
    assert started.status_code == 202
    fork_id = started.json()["id"]
    deadline = time.monotonic() + 10
    while (forked := client.get(f"/api/runs/{fork_id}").json())["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert forked["verdict"] == "passed"
    assert [step["source"] for step in forked["steps"]] == ["recorded"] * 5 + ["edited"] + [
        "live"
    ] * 2
    assert [run["id"] for run in client.get(f"/api/runs/{sample}").json()["forks"]] == [fork_id]

    refused = client.post(f"/api/runs/{sample}/fork", json={"step": 99})
    assert refused.status_code == 409
    assert "no step 99" in refused.json()["detail"]


def test_saved_tests_over_http(client, ollama):
    sample = client.post("/api/sample").json()["id"]
    settings = {"name": "late-refund", "runs": 2, "required_pass_rate": 1}
    assert client.post(f"/api/runs/{sample}/tests", json=settings).status_code == 201
    assert client.post(f"/api/runs/{sample}/tests", json=settings).status_code == 409
    check = "/api/tests/late-refund/check"
    assert client.post(check, json={"live": False}).json()["outcome"] == "unproven"
    assert client.post("/api/tests/nope/check", json={"live": False}).status_code == 404

    decline = {"role": "assistant", "content": '{"reply": "No", "decision": "no_refund"}'}
    look_things_up = [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"function": {"name": name, "arguments": {"order_id": "A-1001"}}}],
        }
        for name in ("lookup_order", "check_refund_policy")
    ]
    ollama.script = [*look_things_up, decline, decline] * 2
    assert client.post(check, json={"live": True}).status_code == 202
    deadline = time.monotonic() + 10
    while True:
        [test] = client.get("/api/tests").json()
        if test["results"][0]["outcome"] != "running":
            break
        assert time.monotonic() < deadline
        time.sleep(0.02)
    result = test["results"][0]
    assert (result["outcome"], result["passes"]) == ("passed", 2)
    assert not test["recording_passes"]

    keep = f"/api/tests/late-refund/recording/{result['passing_run_id']}"
    assert client.post(keep).json()["recording_passes"]
    assert client.post(check, json={"live": False}).json()["outcome"] == "passed"
    assert client.post(f"/api/tests/late-refund/recording/{sample}").status_code == 409
