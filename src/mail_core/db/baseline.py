from __future__ import annotations
import logging
import os
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

if TYPE_CHECKING:
    from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection, Engine, make_url

LOG = logging.getLogger("mail_core.db.baseline")
UNIFIED_BASELINE_REVISION = "20261204_0001"
CURRENT_HEAD_REVISION = "20270101_0008"
CORE_CRITICAL_TABLES: frozenset[str] = frozenset(
    {"accounts", "folders", "messages", "sync_checkpoints"}
)
REMOVED_LEGACY_APP_SETTING_KEYS: tuple[str, ...] = (
    "translation_target_lang",
    "translation_credential_ref",
)


def purge_legacy_app_settings(bind: Engine | Connection) -> None:
    if isinstance(bind, Engine):
        with bind.begin() as conn:
            purge_legacy_app_settings(conn)
        return
    if "app_settings" not in inspect(bind).get_table_names():
        return
    bind.execute(
        text(
            "DELETE FROM app_settings WHERE key IN ('translation_target_lang', 'translation_credential_ref')"
        )
    )


REQUIRED_TABLES: frozenset[str] = frozenset(
    {
        "account_groups",
        "outgoing_messages",
        "outgoing_files",
        "credential_secrets",
        "app_settings",
        "auth_credentials",
        "accounts",
        "account_aliases",
        "folders",
        "messages",
        "message_locations",
        "message_bodies",
        "message_blobs",
        "attachments",
        "sync_checkpoints",
        "remote_operations",
        "folder_stats",
        "message_search",
        "sender_remote_image_allows",
    }
)
_CHECK_CONNECT_TIMEOUT_SECONDS = "10"
_CHECK_STATEMENT_TIMEOUT = "10s"
_BASELINE_ONLY_COLUMNS: frozenset[tuple[str, str]] = frozenset()
_BASELINE_ONLY_INDEXES: frozenset[str] = frozenset()


class MigrationAction(str, Enum):
    EMPTY_DATABASE = "empty_database"
    AT_BASELINE = "at_baseline"
    UPGRADE_TO_HEAD = "upgrade_to_head"
    NEWER_THAN_CODE = "newer_than_code"
    NO_VERSION_WITH_BUSINESS_TABLES = "no_version_with_business_tables"
    UNKNOWN_REVISION = "unknown_revision"
    MULTIPLE_VERSIONS = "multiple_versions"


@dataclass(frozen=True)
class RevisionContext:
    known_revisions: frozenset[str]
    heads: tuple[str, ...]


@dataclass(frozen=True)
class DatabaseState:
    version_rows: tuple[str, ...]
    table_names: frozenset[str]


@dataclass(frozen=True)
class MigrationPlan:
    action: MigrationAction
    current_revision: str | None = None
    version_rows: tuple[str, ...] = ()
    business_tables: tuple[str, ...] = ()
    message: str = ""


class SchemaValidationError(RuntimeError):
    pass


class MigrationMode(str, Enum):
    WRITE = "write"
    CHECK_ONLY = "check_only"
    DRY_RUN = "dry_run"


@dataclass(frozen=True)
class MigrationPolicy:
    initialize_empty_database: bool
    replay_chain_at_baseline: bool


STARTUP_POLICY = MigrationPolicy(
    initialize_empty_database=True, replay_chain_at_baseline=True
)
OFFLINE_POLICY = MigrationPolicy(
    initialize_empty_database=False, replay_chain_at_baseline=False
)


def _is_dated_revision(rev: str) -> bool:
    return (
        len(rev) == 13 and rev[:8].isdigit() and (rev[8] == "_") and rev[9:].isdigit()
    )


def check_connect_url(raw_url: str) -> str:
    url = make_url(raw_url)
    if url.get_backend_name() == "postgresql" and "connect_timeout" not in url.query:
        url = url.update_query_pairs(
            [("connect_timeout", _CHECK_CONNECT_TIMEOUT_SECONDS)]
        )
    return url.render_as_string(hide_password=False)


def configure_read_only(conn: Connection, backend: str) -> None:
    if backend != "postgresql":
        raise ValueError(f"configure_read_only requires PostgreSQL, got {backend!r}")
    conn.execute(text("SET TRANSACTION READ ONLY"))
    conn.execute(text(f"SET LOCAL statement_timeout = '{_CHECK_STATEMENT_TIMEOUT}'"))


@contextmanager
def read_only_connection(raw_url: str) -> Iterator[Connection]:
    backend = make_url(raw_url).get_backend_name()
    engine = create_engine(check_connect_url(raw_url))
    try:
        with engine.connect() as conn:
            configure_read_only(conn, backend)
            try:
                yield conn
            finally:
                conn.rollback()
    finally:
        engine.dispose()


def _baseline_metadata():
    import mail_core.mail.storage
    from mail_core.db.base import Base

    return Base.metadata


def _flatten_diffs(diffs: Any) -> Iterator[tuple]:
    for diff in diffs:
        if isinstance(diff, list):
            yield from _flatten_diffs(diff)
        else:
            yield diff


def _is_ignored_baseline_diff(diff: tuple) -> bool:
    kind = diff[0]
    if kind == "remove_column":
        return (diff[2], getattr(diff[3], "name", None)) in _BASELINE_ONLY_COLUMNS
    if kind == "remove_index":
        return getattr(diff[1], "name", None) in _BASELINE_ONLY_INDEXES
    return False


def _describe_diff(diff: tuple) -> str:
    kind = diff[0]
    if kind in ("add_table", "remove_table"):
        name = getattr(diff[1], "name", str(diff[1]))
        return (
            f"Missing required table: '{name}'."
            if kind == "add_table"
            else f"Unexpected table: '{name}'."
        )
    if kind in ("add_column", "remove_column"):
        col = getattr(diff[3], "name", str(diff[3]))
        return (
            f"Missing column '{diff[2]}.{col}'."
            if kind == "add_column"
            else f"Unexpected column '{diff[2]}.{col}'."
        )
    if kind in ("add_index", "remove_index"):
        idx = diff[1]
        tname = getattr(getattr(idx, "table", None), "name", "?")
        name = getattr(idx, "name", str(idx))
        return (
            f"Missing index '{name}' on '{tname}'."
            if kind == "add_index"
            else f"Unexpected index '{name}' on '{tname}'."
        )
    if kind in ("add_constraint", "remove_constraint"):
        cst = diff[1]
        tname = getattr(getattr(cst, "table", None), "name", "?")
        name = getattr(cst, "name", None) or type(cst).__name__
        return (
            f"Missing constraint '{name}' on '{tname}'."
            if kind == "add_constraint"
            else f"Unexpected constraint '{name}' on '{tname}'."
        )
    if kind.startswith("modify_"):
        return f"Column '{diff[2]}.{diff[3]}' {kind.removeprefix('modify_')} differs: {diff[-2]!r} vs {diff[-1]!r}."
    return f"Schema difference: {diff!r}"


def verify_baseline_schema(bind: Engine | Connection) -> list[str]:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    if isinstance(bind, Engine):
        with bind.connect() as conn:
            return verify_baseline_schema(conn)
    ctx = MigrationContext.configure(
        bind, opts={"compare_type": True, "compare_server_default": False}
    )
    return [
        _describe_diff(diff)
        for diff in _flatten_diffs(compare_metadata(ctx, _baseline_metadata()))
        if not _is_ignored_baseline_diff(diff)
    ]


def verify_for_plan(conn: Connection, plan: MigrationPlan) -> list[str]:
    return (
        verify_baseline_schema(conn)
        if plan.action is MigrationAction.AT_BASELINE
        else []
    )


def alembic_config() -> Config:
    from alembic.config import Config

    here = Path(__file__).resolve().parent
    cfg = Config(str(here / "alembic.ini"))
    cfg.set_main_option("script_location", str(here / "alembic"))
    return cfg


def revision_context(cfg: Config | None = None) -> RevisionContext:
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(cfg or alembic_config())
    return RevisionContext(
        known_revisions=frozenset((r.revision for r in script.walk_revisions())),
        heads=tuple(script.get_heads()),
    )


def _read_version_rows(bind: Engine | Connection) -> list[str]:
    inspector = inspect(bind)
    if "alembic_version" not in inspector.get_table_names():
        return []
    if isinstance(bind, Engine):
        with bind.connect() as conn:
            return list(
                conn.execute(text("SELECT version_num FROM alembic_version"))
                .scalars()
                .all()
            )
    return list(
        bind.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    )


def get_current_alembic_version(bind: Connection | Engine) -> str | None:
    rows = _read_version_rows(bind)
    if len(rows) > 1:
        raise SchemaValidationError(
            f"alembic_version contains {len(rows)} rows; expected at most one."
        )
    return rows[0] if rows else None


def stamp_unified_baseline(
    bind: Engine | Connection,
    *,
    revision: str = UNIFIED_BASELINE_REVISION,
    dry_run: bool = False,
) -> None:
    def _check_action(current: list[str]) -> str:
        if not current:
            return "insert"
        if current == [revision] or current == [CURRENT_HEAD_REVISION]:
            return "noop"
        raise SchemaValidationError(
            f"Refusing to overwrite alembic_version {current!r} with {revision!r}."
        )

    if dry_run:
        _check_action(_read_version_rows(bind))
        return

    def _exec(conn: Connection) -> None:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL, CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
            )
        )
        if _check_action(_read_version_rows(conn)) == "insert":
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
                {"rev": revision},
            )

    if isinstance(bind, Engine):
        with bind.begin() as conn:
            _exec(conn)
    else:
        _exec(bind)


def read_database_state(conn: Connection) -> DatabaseState:
    inspector = inspect(conn)
    table_names = frozenset(inspector.get_table_names())
    version_rows = (
        tuple(
            conn.execute(text("SELECT version_num FROM alembic_version"))
            .scalars()
            .all()
        )
        if "alembic_version" in table_names
        else ()
    )
    return DatabaseState(version_rows=version_rows, table_names=table_names)


def plan_migration(state: DatabaseState, *, context: RevisionContext) -> MigrationPlan:
    version_rows = state.version_rows
    business_tables = tuple(sorted(state.table_names & REQUIRED_TABLES))
    if len(version_rows) > 1:
        return MigrationPlan(
            action=MigrationAction.MULTIPLE_VERSIONS,
            version_rows=version_rows,
            message=f"alembic_version contains {len(version_rows)} rows; expected at most one head.",
        )
    if not version_rows:
        if business_tables:
            return MigrationPlan(
                action=MigrationAction.NO_VERSION_WITH_BUSINESS_TABLES,
                business_tables=business_tables,
                message=f"Database has business tables ({', '.join(business_tables[:5])}) without alembic_version.",
            )
        return MigrationPlan(
            action=MigrationAction.EMPTY_DATABASE,
            message="Database is empty; start mail-core or run alembic upgrade head to initialize.",
        )
    current = version_rows[0]
    if current in context.known_revisions:
        if context.heads and current not in context.heads:
            return MigrationPlan(
                action=MigrationAction.UPGRADE_TO_HEAD,
                current_revision=current,
                version_rows=version_rows,
                message=f"Database is at earlier revision '{current}'; upgrade to '{', '.join(context.heads)}' required.",
            )
        return MigrationPlan(
            action=MigrationAction.AT_BASELINE,
            current_revision=current,
            version_rows=version_rows,
            message=f"Database is at current baseline revision '{current}'.",
        )
    head_text = ", ".join(context.heads) if context.heads else "(none)"
    if (
        context.heads
        and _is_dated_revision(current)
        and all((_is_dated_revision(h) and current > h for h in context.heads))
    ):
        return MigrationPlan(
            action=MigrationAction.NEWER_THAN_CODE,
            current_revision=current,
            version_rows=version_rows,
            message=f"Database revision '{current}' is newer than current build heads ({head_text}).",
        )
    return MigrationPlan(
        action=MigrationAction.UNKNOWN_REVISION,
        current_revision=current,
        version_rows=version_rows,
        message=f"Unrecognized database revision '{current}' (current heads: {head_text}).",
    )


def upgrade_head_and_verify(database_url: str) -> None:
    from alembic import command

    cfg = alembic_config()
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    with read_only_connection(database_url) as conn:
        errors = verify_baseline_schema(conn)
    if errors:
        raise SchemaValidationError(
            "Post-upgrade schema mismatch:\n  - " + "\n  - ".join(errors)
        )


_REFUSAL_ACTIONS: frozenset[MigrationAction] = frozenset(
    {
        MigrationAction.MULTIPLE_VERSIONS,
        MigrationAction.NO_VERSION_WITH_BUSINESS_TABLES,
        MigrationAction.UNKNOWN_REVISION,
        MigrationAction.NEWER_THAN_CODE,
    }
)


def execute_migration(
    database_url: str, *, mode: MigrationMode, policy: MigrationPolicy
) -> MigrationPlan:
    from alembic import command

    cfg = alembic_config()
    context = revision_context(cfg)
    with read_only_connection(database_url) as conn:
        plan = plan_migration(read_database_state(conn), context=context)
        if plan.action in _REFUSAL_ACTIONS:
            raise SchemaValidationError(plan.message)
        if plan.action is MigrationAction.EMPTY_DATABASE and (
            not policy.initialize_empty_database
        ):
            raise SchemaValidationError(plan.message)
        errors = verify_for_plan(conn, plan)
        if errors:
            raise SchemaValidationError(
                "Database schema verification failed:\n  - " + "\n  - ".join(errors)
            )
    if mode is not MigrationMode.WRITE:
        return plan
    if plan.action is MigrationAction.EMPTY_DATABASE:
        cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
        command.upgrade(cfg, "head")
        return plan
    if plan.action is MigrationAction.AT_BASELINE:
        if policy.replay_chain_at_baseline:
            cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
            command.upgrade(cfg, "head")
        else:
            engine = create_engine(check_connect_url(database_url))
            try:
                with engine.begin() as conn:
                    stamp_unified_baseline(conn)
                    purge_legacy_app_settings(conn)
            finally:
                engine.dispose()
        return plan
    if plan.action is MigrationAction.UPGRADE_TO_HEAD:
        upgrade_head_and_verify(database_url)
        return plan
    raise AssertionError(f"Unhandled migration action: {plan.action!r}")


def run_migration(database_url: str | None = None, *, dry_run: bool = False) -> None:
    raw_url = database_url or os.environ.get("MAIL_CORE_DATABASE_URL")
    if not raw_url:
        raise ValueError(
            "Database URL not specified and MAIL_CORE_DATABASE_URL is not set"
        )
    execute_migration(
        raw_url,
        mode=MigrationMode.DRY_RUN if dry_run else MigrationMode.WRITE,
        policy=OFFLINE_POLICY,
    )
