"""Canonical SSE wire event names (architecture §13)."""
from __future__ import annotations
from mail_core.mail.domain.enums import OutboxEventType
SSE_WIRE_EVENTS: frozenset[str] = frozenset((e.value for e in OutboxEventType))
SSE_CORE_CLIENT_EVENTS: tuple[str, ...] = (OutboxEventType.ACCOUNT_UPDATED.value, OutboxEventType.MESSAGE_UPSERTED.value, OutboxEventType.MESSAGE_REMOVED.value, OutboxEventType.FOLDER_STATS_UPDATED.value, OutboxEventType.SYNC_PROGRESS.value, OutboxEventType.SYNC_PLAN_UPDATED.value, OutboxEventType.SYNC_COMPLETED.value, OutboxEventType.SYNC_ERROR.value, OutboxEventType.REMOTE_OPERATION_UPDATED.value, OutboxEventType.CLIENT_RESYNC_HINT.value)
SSE_ARCHIVE_CLIENT_EVENTS: tuple[str, ...] = (OutboxEventType.ARCHIVE_PROGRESS.value, OutboxEventType.ARCHIVE_COMPLETED.value, OutboxEventType.ARCHIVE_PAUSED_QUOTA.value)
