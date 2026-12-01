"""Replace sync requests/targets/job links with plans/targets/executions (t113).

The old control plane mixed user intent, scheduling topology and completion
authority. This revision installs the t113 model:

- ``sync_plans``: one user-visible intent (client id, mode, trigger, scope,
  priority class);
- ``sync_targets``: data goals with an explicit completion criterion
  (delta watermark / baseline+reconcile / discovery generation);
- ``sync_executions``: explicit attempt outcomes
  (queued/running/satisfied/deferred/continued/superseded/failed).

Data migration folds an old background child request into its parent plan,
preserves terminal targets (complete -> satisfied, failed -> failed) and turns
job links into execution history. Open targets stay open and are re-planned by
the new planner. Old tables are dropped; downgrade recreates them and copies
the current state back (background child topology is folded into the parent).

Revision ID: 20261201_0013
Revises: 20261201_0012
"""

from __future__ import annotations

import json
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import postgresql


revision = "20261201_0013"
down_revision = "20261201_0012"
branch_labels = None
depends_on = None

_OPEN_TARGET_STATES = ("queued", "running")
_TARGET_STATE_MAP = {
    "queued": "queued",
    "running": "running",
    "complete": "satisfied",
    "partial": "failed",
    "failed": "failed",
    "cancelled": "cancelled",
    "blocked": "failed",
}
_OUTCOME_MAP = {
    "queued": "queued",
    "running": "running",
    "complete": "satisfied",
    "failed": "failed",
}
_PLAN_STATE_MAP = {
    "queued": "queued",
    "running": "running",
    "complete": "complete",
    "failed": "failed",
    "cancelled": "cancelled",
}


def _new_uuid(value: object) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _scope_to_intent(scope: dict | None, *, maintenance: bool, mode: str, trigger: str) -> dict:
    scope = scope or {}
    kind = None
    if scope.get("folder_id"):
        kind = "folder"
    elif scope.get("account_id"):
        kind = "maintenance_account" if maintenance else "account"
    elif scope.get("group_id"):
        kind = "group"
    else:
        kind = "maintenance_all" if maintenance else "all"
    canonical: dict = {"kind": kind}
    for key in ("account_id", "group_id", "folder_id"):
        if scope.get(key):
            canonical[key] = str(scope[key])
    if scope.get("folder_role") and kind not in ("folder",):
        canonical["folder_role"] = str(scope["folder_role"])
    if scope.get("all") and kind in ("all", "maintenance_all"):
        canonical["kind"] = kind
    return {
        "mode": mode,
        "trigger": trigger,
        "priority_class": "maintenance" if maintenance else "foreground",
        "scope": canonical,
    }


def _target_kind(phases: list[str]) -> str:
    if any(phase == "folder_discovery" for phase in phases):
        return "discovery"
    if any(phase in ("metadata", "initialization") for phase in phases):
        return "metadata"
    return "delta"


def _folded_plan_state(target_states: list[str]) -> tuple[str, bool]:
    if not target_states:
        # A request with no targets settled immediately under the old model.
        return "complete", True
    if all(state in ("satisfied", "cancelled") for state in target_states):
        return ("failed" if any(state == "cancelled" for state in target_states) else "complete"), True
    if any(state in _OPEN_TARGET_STATES for state in target_states):
        if any(state == "running" or state in ("satisfied", "failed", "cancelled") for state in target_states):
            return "running", False
        return "queued", False
    if any(state == "failed" for state in target_states):
        return "failed", True
    return "complete", True


def _upgrade_from_legacy(conn: sa.Connection) -> None:
    requests = [
        dict(row)
        for row in conn.execute(
            text(
                """
                SELECT id, client_request_id, mode, trigger, state, scope,
                       created_at, finished_at
                  FROM sync_requests
                 ORDER BY created_at, id
                """
            )
        ).mappings()
    ]
    if not requests:
        return
    targets = [
        dict(row)
        for row in conn.execute(
            text(
                """
                SELECT id, request_id, account_id, folder_id, target_key, state,
                       error_code, safe_error, created_at, finished_at
                  FROM sync_request_targets
                 ORDER BY created_at, id
                """
            )
        ).mappings()
    ]
    links = [
        dict(row)
        for row in conn.execute(
            text(
                """
                SELECT id, target_id, job_id, needs_successor, phase, status,
                       created_at, finished_at
                  FROM sync_request_target_jobs
                 ORDER BY created_at, id
                """
            )
        ).mappings()
    ]

    folder_roles = {
        row["id"]: row["role"]
        for row in conn.execute(text("SELECT id, role FROM folders")).mappings()
    }
    request_by_id = {row["id"]: row for row in requests}
    child_parent: dict[object, object] = {}
    for row in requests:
        scope = row["scope"] or {}
        parent_id = _new_uuid(scope.get("parent_request_id"))
        if parent_id in request_by_id and parent_id != row["id"]:
            child_parent[row["id"]] = parent_id
    background_children: dict[object, list[object]] = {}
    for child_id, parent_id in child_parent.items():
        background_children.setdefault(parent_id, []).append(child_id)

    phases_by_target: dict[object, list[str]] = {}
    links_by_target: dict[object, list[dict]] = {}
    for link in links:
        phases_by_target.setdefault(link["target_id"], []).append(str(link["phase"] or "sync"))
        links_by_target.setdefault(link["target_id"], []).append(link)
    targets_by_request: dict[object, list[dict]] = {}
    for target in targets:
        targets_by_request.setdefault(target["request_id"], []).append(target)

    plan_target_states: dict[object, list[str]] = {}
    for request in requests:
        request_id = request["id"]
        is_child = request_id in child_parent
        if is_child:
            continue
        children = background_children.get(request_id, [])
        scope = request["scope"] or {}
        is_explicit_background = bool(scope.get("background"))
        maintenance = bool(children) or is_explicit_background
        intent = _scope_to_intent(
            scope,
            maintenance=maintenance,
            mode=str(request["mode"]),
            trigger=str(request["trigger"]),
        )
        plan_id = request_id
        conn.execute(
            text(
                """
                INSERT INTO sync_plans (
                    id, client_request_id, mode, trigger, priority_class, state,
                    intent, zero_target_reason, created_at, finished_at
                ) VALUES (
                    :id, :client_request_id, :mode, :trigger, :priority_class, :state,
                    '{}'::jsonb, NULL, :created_at, :finished_at
                )
                """
            ),
            {
                "id": plan_id,
                "client_request_id": f"{request['client_request_id']}",
                "mode": "delta" if str(request["mode"]) == "full" else str(request["mode"]),
                "trigger": str(request["trigger"]),
                "priority_class": "maintenance" if maintenance else "foreground",
                "state": _PLAN_STATE_MAP.get(str(request["state"]), "queued"),
                "created_at": request["created_at"],
                "finished_at": request["finished_at"],
            },
        )
        # Replace the JSON placeholder through a typed UPDATE (psycopg binds
        # dicts only through JSONB-aware parameters).
        conn.execute(
            text("UPDATE sync_plans SET intent = CAST(:intent AS jsonb) WHERE id = :id"),
            {"intent": json.dumps(intent), "id": plan_id},
        )

        target_rows = list(targets_by_request.get(request_id, []))
        for child_id in children:
            target_rows.extend(targets_by_request.get(child_id, []))
        states: list[str] = []
        seen_keys: set[str] = set()
        for target in target_rows:
            if str(target["target_key"]) in seen_keys:
                # The parent and a folded child can name the same target; the
                # new plan/target model is unique per plan key.
                continue
            seen_keys.add(str(target["target_key"]))
            kind = _target_kind(phases_by_target.get(target["id"], []))
            if (
                target["folder_id"] is None
                and "folder:all:role:all" in str(target["target_key"])
            ):
                # Account discovery keys are discovery targets regardless of
                # the legacy link phase spelling.
                kind = "discovery"
            if maintenance and kind == "discovery":
                priority_class = "background"
            elif maintenance and folder_roles.get(target["folder_id"]) == "inbox":
                priority_class = "foreground"
            elif maintenance:
                priority_class = "background"
            elif target["request_id"] in child_parent:
                priority_class = "background"
            else:
                priority_class = "foreground"
            state = _TARGET_STATE_MAP.get(str(target["state"]), "queued")
            error_code = target["error_code"]
            safe_error = target["safe_error"]
            if kind == "discovery" and target["account_id"] is None:
                state = "failed"
                error_code = "account_deleted"
                safe_error = "Account was deleted before the sync completed"
            elif (
                state in _OPEN_TARGET_STATES
                and target["folder_id"] is None
                and kind != "discovery"
            ):
                # The folder was deleted under the old FK (SET NULL). There is
                # no data target left to execute; settle it explicitly.
                state = "failed"
                error_code = "folder_deleted"
                safe_error = "Folder no longer exists on the server"
            states.append(state)
            conn.execute(
                text(
                    """
                    INSERT INTO sync_targets (
                        id, plan_id, account_id, folder_id, folder_role, target_key,
                        kind, priority_class, state, requested_at, error_code,
                        safe_error, created_at, finished_at
                    ) VALUES (
                        :id, :plan_id, :account_id, :folder_id, NULL, :target_key,
                        :kind, :priority_class, :state, :requested_at, :error_code,
                        :safe_error, :created_at, :finished_at
                    )
                    """
                ),
                {
                    "id": target["id"],
                    "plan_id": plan_id,
                    "account_id": target["account_id"],
                    "folder_id": target["folder_id"],
                    "target_key": target["target_key"],
                    "kind": kind,
                    "priority_class": priority_class,
                    "state": state,
                    "requested_at": target["created_at"],
                    "error_code": error_code,
                    "safe_error": safe_error,
                    "created_at": target["created_at"],
                    "finished_at": target["finished_at"],
                },
            )
            for link in links_by_target.get(target["id"], []):
                status = str(link["status"])
                outcome = _OUTCOME_MAP.get(status, "superseded")
                if status in _OPEN_TARGET_STATES and bool(link["needs_successor"]):
                    outcome = "superseded"
                finished_at = link["finished_at"]
                if outcome in _OPEN_TARGET_STATES:
                    finished_at = None
                conn.execute(
                    text(
                        """
                        INSERT INTO sync_executions (
                            id, target_id, job_id, phase, outcome, detail,
                            created_at, finished_at
                        ) VALUES (
                            :id, :target_id, :job_id, :phase, :outcome,
                            '{}'::jsonb, :created_at, :finished_at
                        )
                        """
                    ),
                    {
                        "id": link["id"],
                        "target_id": target["id"],
                        "job_id": link["job_id"],
                        "phase": str(link["phase"] or "sync"),
                        "outcome": outcome,
                        "created_at": link["created_at"],
                        "finished_at": finished_at,
                    },
                )
        state, terminal = _folded_plan_state(states)
        conn.execute(
            text(
                """
                UPDATE sync_plans
                   SET state = :state,
                       finished_at = CASE WHEN :terminal THEN COALESCE(:finished_at, now()) ELSE NULL END
                 WHERE id = :id
                """
            ),
            {
                "state": state,
                "terminal": terminal,
                "finished_at": request["finished_at"],
                "id": plan_id,
            },
        )


def upgrade() -> None:
    op.add_column(
        "sync_checkpoints",
        sa.Column("last_reconciled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "sync_checkpoints",
        sa.Column("last_delta_data_settled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "sync_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("client_request_id", sa.String(length=64), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column(
            "priority_class",
            sa.String(length=16),
            server_default=sa.text("'foreground'"),
            nullable=False,
        ),
        sa.Column("state", sa.String(length=16), server_default=sa.text("'queued'"), nullable=False),
        sa.Column(
            "intent",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("zero_target_reason", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_request_id"),
    )
    op.create_index("ix_sync_plans_state_created", "sync_plans", ["state", "created_at"], unique=False)
    op.create_table(
        "sync_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sync_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("folder_role", sa.String(length=32), nullable=True),
        sa.Column("target_key", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column(
            "priority_class",
            sa.String(length=16),
            server_default=sa.text("'foreground'"),
            nullable=False,
        ),
        sa.Column("state", sa.String(length=16), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("safe_error", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "target_key", name="uq_sync_targets_plan_key"),
    )
    op.create_index("ix_sync_target_plan_state", "sync_targets", ["plan_id", "state"], unique=False)
    op.create_index(
        "ix_sync_target_account_state", "sync_targets", ["account_id", "state"], unique=False
    )
    op.create_index(
        "ix_sync_target_state_created", "sync_targets", ["state", "created_at"], unique=False
    )
    op.create_table(
        "sync_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "target_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sync_targets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("worker_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("phase", sa.String(length=32), nullable=False),
        sa.Column(
            "outcome", sa.String(length=16), server_default=sa.text("'queued'"), nullable=False
        ),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_sync_executions_target_created",
        "sync_executions",
        ["target_id", "created_at"],
        unique=False,
    )
    op.create_index("ix_sync_executions_job", "sync_executions", ["job_id"], unique=False)
    op.create_index("ix_sync_executions_outcome", "sync_executions", ["outcome"], unique=False)

    _upgrade_from_legacy(op.get_bind())

    # One open execution per target: legacy links could hold several open
    # attempts for the same target; keep the newest and supersede the rest.
    op.execute(
        text(
            """
            UPDATE sync_executions AS e
               SET outcome = 'superseded', finished_at = now()
             WHERE e.outcome IN ('queued', 'running')
               AND EXISTS (
                   SELECT 1 FROM sync_executions AS newer
                    WHERE newer.target_id = e.target_id
                      AND newer.outcome IN ('queued', 'running')
                      AND (newer.created_at, newer.id) > (e.created_at, e.id)
               )
            """
        )
    )
    op.create_index(
        "ix_sync_runs_discovery_generation",
        "sync_runs",
        ["account_id", "phase", "status", "finished_at"],
        unique=False,
    )
    op.create_index(
        "uq_sync_execution_open_target",
        "sync_executions",
        ["target_id"],
        unique=True,
        postgresql_where=text("outcome IN ('queued', 'running')"),
    )

    op.drop_table("sync_request_target_jobs")
    op.drop_table("sync_request_targets")
    op.drop_table("sync_requests")


def _downgrade_legacy(conn: sa.Connection) -> None:
    plans = [
        dict(row)
        for row in conn.execute(
            text(
                """
                SELECT id, client_request_id, mode, trigger, priority_class, state,
                       intent, created_at, finished_at
                  FROM sync_plans
                 ORDER BY created_at, id
                """
            )
        ).mappings()
    ]
    targets = [
        dict(row)
        for row in conn.execute(
            text(
                """
                SELECT id, plan_id, account_id, folder_id, target_key, state,
                       error_code, safe_error, created_at, finished_at
                  FROM sync_targets
                 ORDER BY created_at, id
                """
            )
        ).mappings()
    ]
    executions = [
        dict(row)
        for row in conn.execute(
            text(
                """
                SELECT id, target_id, job_id, phase, outcome, created_at, finished_at
                  FROM sync_executions
                 ORDER BY created_at, id
                """
            )
        ).mappings()
    ]
    for plan in plans:
        intent = plan["intent"] or {}
        scope = dict(intent.get("scope") or {})
        old_scope: dict = {}
        kind = scope.get("kind")
        if kind == "folder":
            old_scope["folder_id"] = scope.get("folder_id")
        elif kind in ("account", "maintenance_account"):
            old_scope["account_id"] = scope.get("account_id")
            if kind == "maintenance_account":
                old_scope["background"] = True
        elif kind == "group":
            old_scope["group_id"] = scope.get("group_id")
        else:
            old_scope["all"] = True
            if kind == "maintenance_all":
                old_scope["background"] = True
        if scope.get("folder_role") and kind != "folder":
            old_scope["folder_role"] = scope["folder_role"]
        old_state = {
            "queued": "queued",
            "running": "running",
            "complete": "complete",
            "failed": "failed",
            "cancelled": "failed",
        }.get(str(plan["state"]), "queued")
        conn.execute(
            text(
                """
                INSERT INTO sync_requests (
                    id, client_request_id, mode, trigger, state, scope,
                    created_at, finished_at
                ) VALUES (
                    :id, :client_request_id, :mode, :trigger, :state,
                    CAST(:scope AS jsonb), :created_at, :finished_at
                )
                """
            ),
            {
                "id": plan["id"],
                "client_request_id": plan["client_request_id"],
                "mode": plan["mode"],
                "trigger": plan["trigger"],
                "state": old_state,
                "scope": json.dumps(old_scope),
                "created_at": plan["created_at"],
                "finished_at": plan["finished_at"],
            },
        )
    for target in targets:
        old_state = {
            "queued": "queued",
            "running": "running",
            "satisfied": "complete",
            "failed": "failed",
            "cancelled": "failed",
        }.get(str(target["state"]), "queued")
        conn.execute(
            text(
                """
                INSERT INTO sync_request_targets (
                    id, request_id, account_id, folder_id, target_key, state,
                    error_code, safe_error, created_at, finished_at
                ) VALUES (
                    :id, :request_id, :account_id, :folder_id, :target_key, :state,
                    :error_code, :safe_error, :created_at, :finished_at
                )
                """
            ),
            {
                "id": target["id"],
                "request_id": target["plan_id"],
                "account_id": target["account_id"],
                "folder_id": target["folder_id"],
                "target_key": target["target_key"],
                "state": old_state,
                "error_code": target["error_code"],
                "safe_error": target["safe_error"],
                "created_at": target["created_at"],
                "finished_at": target["finished_at"],
            },
        )
    seen: set[tuple[object, object]] = set()
    for execution in executions:
        if execution["job_id"] is None:
            continue
        key = (execution["target_id"], execution["job_id"])
        if key in seen:
            continue
        seen.add(key)
        status = {
            "queued": "queued",
            "running": "running",
            "satisfied": "complete",
            "continued": "queued",
            "deferred": "queued",
            "superseded": "queued",
            "failed": "failed",
        }.get(str(execution["outcome"]), "queued")
        conn.execute(
            text(
                """
                INSERT INTO sync_request_target_jobs (
                    id, target_id, job_id, needs_successor, phase, folder_id,
                    status, error_code, safe_error, created_at, finished_at
                ) VALUES (
                    :id, :target_id, :job_id, false, :phase, NULL,
                    :status, NULL, NULL, :created_at, :finished_at
                )
                """
            ),
            {
                "id": execution["id"],
                "target_id": execution["target_id"],
                "job_id": execution["job_id"],
                "phase": execution["phase"],
                "status": status,
                "created_at": execution["created_at"],
                "finished_at": execution["finished_at"],
            },
        )


def downgrade() -> None:
    op.create_table(
        "sync_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("client_request_id", sa.String(length=64), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column("state", sa.String(length=32), server_default=sa.text("'queued'"), nullable=False),
        sa.Column(
            "scope",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_request_id"),
    )
    op.create_index("ix_sync_requests_state_created", "sync_requests", ["state", "created_at"], unique=False)
    op.create_table(
        "sync_request_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "request_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sync_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("target_key", sa.String(length=255), nullable=False),
        sa.Column("state", sa.String(length=32), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("safe_error", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_id", "target_key", name="uq_sync_targets_request_key"),
    )
    op.create_index(
        "ix_sync_targets_account_state", "sync_request_targets", ["account_id", "state"], unique=False
    )
    op.create_table(
        "sync_request_target_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "target_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sync_request_targets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("needs_successor", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("phase", sa.String(length=64), server_default=sa.text("'sync'"), nullable=False),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=32), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("safe_error", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["worker_jobs.id"], name="fk_sync_target_jobs_job", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("target_id", "job_id", name="uq_sync_target_jobs_target_job"),
    )
    op.create_index("ix_sync_request_target_jobs_job", "sync_request_target_jobs", ["job_id"], unique=False)

    _downgrade_legacy(op.get_bind())

    op.drop_table("sync_executions")
    op.drop_table("sync_targets")
    op.drop_table("sync_plans")
    op.drop_index("ix_sync_runs_discovery_generation", table_name="sync_runs")
    op.drop_column("sync_checkpoints", "last_delta_data_settled_at")
    op.drop_column("sync_checkpoints", "last_reconciled_at")
