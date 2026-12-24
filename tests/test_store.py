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
