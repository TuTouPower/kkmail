"""Domain enums shared across mail-core (no FastAPI / provider imports)."""

from __future__ import annotations

from enum import StrEnum


class ProviderType(StrEnum):
    IMAP = "imap"
    GRAPH = "graph"


class FolderRole(StrEnum):
    INBOX = "inbox"
    SENT = "sent"
    DRAFTS = "drafts"
    TRASH = "trash"
    JUNK = "junk"
    ARCHIVE = "archive"
    FLAGGED = "flagged"
    ALL = "all"
    IMPORTANT = "important"
    OTHER = "other"


class FolderRemoteState(StrEnum):
    """Whether a folder was observed in the latest successful remote discovery.

    Orthogonal to ``Folder.kind`` (``container`` / ``view``) and protocol
    ``Folder.selectable`` (``\\Noselect`` containers vs selectable folders).
    """

    ACTIVE = "active"
    MISSING = "missing"


class CredentialState(StrEnum):
    """Whether the stored credential can still authenticate with the provider."""

    VALID = "valid"
    INVALID = "invalid"


class ConnectivityState(StrEnum):
    """Transport reachability of the provider, tracked by the circuit breaker."""

    CONNECTED = "connected"
    DEGRADED = "degraded"
    UNREACHABLE = "unreachable"


class SyncActivity(StrEnum):
    """Whether a sync job is currently executing for the account."""

    IDLE = "idle"
    SYNCING = "syncing"


class SyncRunStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"


class SyncPhase(StrEnum):
    FOLDER_DISCOVERY = "folder_discovery"
    METADATA = "metadata"
    INCREMENTAL_READY = "incremental_ready"
    MIME_ARCHIVE = "mime_archive"
    RECONCILE = "reconcile"


class ArchiveState(StrEnum):
    METADATA_SYNCED = "metadata_synced"
    ARCHIVE_PENDING = "archive_pending"
    ARCHIVE_IN_PROGRESS = "archive_in_progress"
    ARCHIVE_PAUSED_QUOTA = "archive_paused_quota"
    ARCHIVE_FAILED = "archive_failed"
    ARCHIVE_COMPLETE = "archive_complete"


class RemoteOperationStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    FAILED = "failed"


class JobType(StrEnum):
    SYNC_ACCOUNT_FOLDERS = "sync_account_folders"
    SYNC_FOLDER_METADATA = "sync_folder_metadata"
    SYNC_FOLDER_DELTA = "sync_folder_delta"
    RECONCILE_FOLDER = "reconcile_folder"
    REMOTE_OPERATION_PUSH = "remote_operation_push"
    ARCHIVE_MIME_BATCH = "archive_mime_batch"
    OUTBOX_DISPATCH_WAKE = "outbox_dispatch_wake"
    GC_BLOBS = "gc_blobs"
    BACKUP_RUN = "backup_run"


class JobStatus(StrEnum):
    PENDING = "pending"
    CLAIMED = "claimed"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExecutionOrigin(StrEnum):
    """First-class execution lineage of a worker job."""

    FOREGROUND = "foreground"
    BACKGROUND = "background"


def normalize_execution_origin(value: ExecutionOrigin | str) -> ExecutionOrigin:
    """Validate and normalize a worker job execution origin."""
    if isinstance(value, ExecutionOrigin):
        return value
    if isinstance(value, str):
        return ExecutionOrigin(value.strip().lower())
    raise ValueError(f"invalid execution_origin: {value!r}")


class SyncPlanState(StrEnum):
    """Lifecycle of a user-visible sync plan."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SyncTargetKind(StrEnum):
    """Data completion criterion of a sync target."""

    DELTA = "delta"
    METADATA = "metadata"
    DISCOVERY = "discovery"


class SyncTargetState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SATISFIED = "satisfied"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SyncExecutionOutcome(StrEnum):
    """Explicit outcome of one target execution attempt."""

    QUEUED = "queued"
    RUNNING = "running"
    SATISFIED = "satisfied"
    DEFERRED = "deferred"
    CONTINUED = "continued"
    SUPERSEDED = "superseded"
    FAILED = "failed"


class SyncPriorityClass(StrEnum):
    FOREGROUND = "foreground"
    BACKGROUND = "background"


class OutboxEventType(StrEnum):
    ACCOUNT_UPDATED = "account.updated"
    MESSAGE_UPSERTED = "message.upserted"
    MESSAGE_REMOVED = "message.removed"
    FOLDER_STATS_UPDATED = "folder.stats_updated"
    SYNC_PROGRESS = "sync.progress"
    SYNC_PLAN_UPDATED = "sync.plan_updated"
    SYNC_COMPLETED = "sync.completed"
    SYNC_ERROR = "sync.error"
    ARCHIVE_PROGRESS = "archive.progress"
    ARCHIVE_COMPLETED = "archive.completed"
    ARCHIVE_PAUSED_QUOTA = "archive.paused_quota"
    REMOTE_OPERATION_UPDATED = "remote_operation.updated"
    CLIENT_RESYNC_HINT = "client.resync_hint"
