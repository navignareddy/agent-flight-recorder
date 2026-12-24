from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

import flight_recorder as afr
from flight_recorder.store import Base


def test_migrations_match_the_models(store):
    with store.engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_steps_survive_a_killed_process(tmp_path, run_python):
    url = f"sqlite:///{tmp_path}/runs.db"
    result = run_python(
        f"""
import os
import flight_recorder as afr

@afr.record_tool(effect="read")
def works():
    return 1

@afr.record_tool(effect="read")
def dies():
    os._exit(9)

@afr.agent("doomed")
def doomed(input, config):
    works()
    dies()

afr.record(afr.Store({url!r}), "doomed", None, {{}})
"""
    )
    assert result.returncode == 9
    [run] = afr.Store(url).list_runs()
    assert run.status == "running"
    assert [step.name for step in afr.Store(url).get_run(run.id).steps] == ["works"]


def test_a_phase_1_database_is_upgraded_in_place(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, text

    from flight_recorder.store import alembic_config

    url = f"sqlite:///{tmp_path}/old.db"
    command.upgrade(alembic_config(url), "0001")
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO runs (id, agent_name, code_version, mode, status, input_json, "
                "config_json, checks_json, created_at) VALUES "
                "('old', 'a', 'v', 'record', 'completed', '1', '{}', '[]', '2026-12-24 00:00:00')"
            )
        )
        db.execute(
            text(
                'INSERT INTO steps (run_id, "index", kind, name, input_json, output_json, '
                "request_hash, latency_ms) VALUES ('old', 1, 'time', 'now', '{}', '1', 'h', 0)"
            )
        )
    engine.dispose()
    run = afr.Store(url).get_run("old")
    assert run.fork_json is None
    assert run.steps[0].source == "live"
