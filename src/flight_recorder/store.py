"""Storage for runs and steps, on PostgreSQL or SQLite."""

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import JSON, DateTime, ForeignKey, create_engine, event, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship

from .recorder import Step

DEFAULT_URL = "sqlite:///.afr/flight_recorder.db"


# Columns use plain JSON, not PostgreSQL's JSONB. JSONB reorders object keys, so an agent that
# serialises a replayed result would produce different text and appear to diverge.
class Base(DeclarativeBase):
    pass


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(primary_key=True)
    agent_name: Mapped[str] = mapped_column(index=True)
    code_version: Mapped[str]
    # record, replay or fork, or made automatically: test (live check) or search (root cause)
    mode: Mapped[str]
    status: Mapped[str]  # running, completed, error or diverged
    verdict: Mapped[str | None]  # passed, failed, or empty when it was not judged
    parent_run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"), index=True)
    input_json: Mapped[Any] = mapped_column(JSON)
    config_json: Mapped[Any] = mapped_column(JSON)
    checks_json: Mapped[Any] = mapped_column(JSON)
    failed_checks_json: Mapped[Any | None] = mapped_column(JSON(none_as_null=True))
    output_json: Mapped[Any | None] = mapped_column(JSON(none_as_null=True))
    error_json: Mapped[Any | None] = mapped_column(JSON(none_as_null=True))
    divergence_json: Mapped[Any | None] = mapped_column(JSON(none_as_null=True))
    # For forks: {"step": 6, "edit": {"field": "output", "value": ...} or null, "seed": 1}
    fork_json: Mapped[Any | None] = mapped_column(JSON(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    duration_ms: Mapped[float | None]

    steps: Mapped[list["StepRow"]] = relationship(order_by="StepRow.index")


class StepRow(Base):
    __tablename__ = "steps"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    index: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]  # llm, tool, time or random
    name: Mapped[str]
    effect: Mapped[str | None]  # read or write, for tools
    input_json: Mapped[Any] = mapped_column(JSON)
    output_json: Mapped[Any | None] = mapped_column(JSON(none_as_null=True))
    error_json: Mapped[Any | None] = mapped_column(JSON(none_as_null=True))
    request_hash: Mapped[str]
    latency_ms: Mapped[float]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    source: Mapped[str] = mapped_column(default="live", server_default="live")


class ResultRow(Base):
    """One check of a saved test."""

    __tablename__ = "test_results"

    id: Mapped[str] = mapped_column(primary_key=True)
    test_name: Mapped[str] = mapped_column(index=True)
    live: Mapped[bool]
    outcome: Mapped[str]  # running, passed, failed, diverged, unproven or error
    message: Mapped[str | None]
    passes: Mapped[int]
    runs: Mapped[int]
    required_pass_rate: Mapped[float]
    run_ids_json: Mapped[Any] = mapped_column(JSON)
    commit_sha: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class SearchRow(Base):
    """One root-cause search."""

    __tablename__ = "searches"

    id: Mapped[str] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    good_run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    status: Mapped[str]  # running, found, not_found or stopped
    message: Mapped[str | None]
    cause_step: Mapped[int | None]
    runs: Mapped[int]
    confirm: Mapped[int]
    candidates_json: Mapped[Any] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    config.attributes["url"] = url
    return config


class Store:
    def __init__(self, url: str = DEFAULT_URL):
        """Open the database, creating or upgrading its tables if needed."""
        prefix = "sqlite:///"
        if url.startswith(prefix) and url != prefix:
            Path(url.removeprefix(prefix)).parent.mkdir(parents=True, exist_ok=True)
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
        command.upgrade(alembic_config(url), "head")
        self.engine = create_engine(url)
        if self.engine.dialect.name == "sqlite":

            @event.listens_for(self.engine, "connect")
            def enforce_foreign_keys(connection, _record) -> None:
                connection.execute("PRAGMA foreign_keys=ON")

    def create_run(self, **fields: Any) -> str:
        run_id = uuid.uuid4().hex[:12]
        with Session(self.engine) as db, db.begin():
            db.add(RunRow(id=run_id, status="running", created_at=datetime.now(UTC), **fields))
        return run_id

    def add_step(self, run_id: str, step: Step) -> None:
        """Save one step straight away, so a crashed agent still leaves a usable trace."""
        with Session(self.engine) as db, db.begin():
            db.add(
                StepRow(
                    run_id=run_id,
                    index=step.index,
                    kind=step.kind,
                    name=step.name,
                    effect=step.effect,
                    input_json=step.input,
                    output_json=step.output,
                    error_json=step.error,
                    request_hash=step.request_hash,
                    latency_ms=step.latency_ms,
                    input_tokens=step.input_tokens,
                    output_tokens=step.output_tokens,
                    source=step.source,
                )
            )

    def finish_run(self, run_id: str, **fields: Any) -> None:
        with Session(self.engine) as db, db.begin():
            run = db.get_one(RunRow, run_id)
            for name, value in fields.items():
                setattr(run, name, value)

    def get_run(self, run_id: str) -> RunRow:
        """Load a run and its steps. Raises KeyError if there is no such run."""
        with Session(self.engine, expire_on_commit=False) as db:
            run = db.get(RunRow, run_id)
            if run is None:
                raise KeyError(run_id)
            list(run.steps)
            db.expunge_all()
            return run

    def list_runs(self, limit: int = 50) -> list[RunRow]:
        with Session(self.engine, expire_on_commit=False) as db:
            query = select(RunRow).order_by(RunRow.created_at.desc()).limit(limit)
            return list(db.scalars(query))

    def list_forks(self, run_id: str) -> list[RunRow]:
        with Session(self.engine, expire_on_commit=False) as db:
            query = (
                select(RunRow)
                .where(RunRow.parent_run_id == run_id, RunRow.mode == "fork")
                .order_by(RunRow.created_at)
            )
            return list(db.scalars(query))

    def create_result(self, **fields: Any) -> ResultRow:
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            result = ResultRow(id=uuid.uuid4().hex[:12], created_at=datetime.now(UTC), **fields)
            db.add(result)
        return result

    def save_result(self, result: ResultRow, **fields: Any) -> ResultRow:
        for name, value in fields.items():
            setattr(result, name, value)
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            db.merge(result)
        return result

    def create_search(self, **fields: Any) -> SearchRow:
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            search = SearchRow(id=uuid.uuid4().hex[:12], created_at=datetime.now(UTC), **fields)
            db.add(search)
        return search

    def save_search(self, search: SearchRow, **fields: Any) -> SearchRow:
        for name, value in fields.items():
            setattr(search, name, value)
        with Session(self.engine, expire_on_commit=False) as db, db.begin():
            db.merge(search)
        return search

    def get_search(self, search_id: str) -> SearchRow:
        with Session(self.engine, expire_on_commit=False) as db:
            search = db.get(SearchRow, search_id)
        if search is None:
            raise KeyError(search_id)
        return search

    def list_searches(self, run_id: str) -> list[SearchRow]:
        with Session(self.engine, expire_on_commit=False) as db:
            query = (
                select(SearchRow)
                .where(SearchRow.run_id == run_id)
                .order_by(SearchRow.created_at.desc())
            )
            return list(db.scalars(query))

    def list_passing_runs(self, agent_name: str) -> list[RunRow]:
        """Newest first. Leaves out replays, which have no steps, and the search's own forks."""
        with Session(self.engine, expire_on_commit=False) as db:
            query = (
                select(RunRow)
                .where(RunRow.agent_name == agent_name, RunRow.verdict == "passed")
                .where(RunRow.mode.in_(["record", "fork", "test"]))
                .order_by(RunRow.created_at.desc())
            )
            return list(db.scalars(query))

    def list_results(self, test_name: str, limit: int = 20) -> list[ResultRow]:
        with Session(self.engine, expire_on_commit=False) as db:
            query = (
                select(ResultRow)
                .where(ResultRow.test_name == test_name)
                .order_by(ResultRow.created_at.desc())
                .limit(limit)
            )
            return list(db.scalars(query))

    def close_abandoned_work(self) -> None:
        """Mark forks and live checks that a stopped server left unfinished."""
        problem = {
            "module": "builtins",
            "type": "Interrupted",
            "message": "The server stopped before this run finished. Start it again.",
        }
        with Session(self.engine) as db, db.begin():
            query = select(RunRow).where(
                RunRow.mode.in_(["fork", "test", "search"]), RunRow.status == "running"
            )
            for run in db.scalars(query):
                run.status, run.error_json = "error", problem
            for result in db.scalars(select(ResultRow).where(ResultRow.outcome == "running")):
                result.outcome, result.message = "error", problem["message"]
            for search in db.scalars(select(SearchRow).where(SearchRow.status == "running")):
                search.status, search.message = "stopped", problem["message"]

    def count_steps(self, run_ids: list[str]) -> dict[str, int]:
        with Session(self.engine) as db:
            query = (
                select(StepRow.run_id, func.count())
                .where(StepRow.run_id.in_(run_ids))
                .group_by(StepRow.run_id)
            )
            return {run_id: count for run_id, count in db.execute(query)}

    def export_run(self, run_id: str) -> dict[str, Any]:
        """Turn a recorded run into plain JSON that `import_run` can load elsewhere."""
        run = self.get_run(run_id)
        steps = [_columns(step) for step in run.steps]
        for step in steps:
            del step["run_id"]
        return {
            "run": _columns(run) | {"created_at": run.created_at.isoformat()},
            "steps": steps,
        }

    def import_run(self, exported: dict[str, Any]) -> str:
        """Add an exported run. Does nothing if a run with the same id is already stored."""
        fields = exported["run"]
        with Session(self.engine) as db, db.begin():
            if db.get(RunRow, fields["id"]) is None:
                created_at = datetime.fromisoformat(fields["created_at"])
                db.add(RunRow(**fields | {"created_at": created_at}))
                db.flush()
                db.add_all(StepRow(run_id=fields["id"], **step) for step in exported["steps"])
        return fields["id"]


def as_utc(moment: datetime) -> datetime:
    """SQLite drops the time zone. Times are always saved in UTC, so put it back."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _columns(row: Base) -> dict[str, Any]:
    return {column.key: getattr(row, column.key) for column in row.__table__.columns}


def recorded_steps(run: RunRow) -> list[Step]:
    return [
        Step(
            index=row.index,
            kind=row.kind,
            name=row.name,
            effect=row.effect,
            input=row.input_json,
            request_hash=row.request_hash,
            output=row.output_json,
            error=row.error_json,
            latency_ms=row.latency_ms,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            source=row.source,
        )
        for row in run.steps
    ]
