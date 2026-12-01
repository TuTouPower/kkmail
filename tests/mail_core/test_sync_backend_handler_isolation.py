"""Adoption fixes for the sync backend review (failure-domain isolation).

Background isolation is expressed either through ``SyncPlan.priority_class``
lineage (resolved via ``plan_id``) or through an explicit top-level
``background`` marker on silent/periodic jobs.  Account failures are
classified orthogonally by ``account_failure_kind`` so that a transport blip
can never be mistaken for an invalid credential.  The previous
MagicMock-based tests asserted a since-deleted ``_is_background_sync`` helper
and a single ``account_sync_failure_status`` enum; their semantics no longer
exist, so they were rewritten rather than having their expectations nudged to
the new output.  The real create/discovery/handler chain is covered by
test_sync_background_lineage.py.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

import pytest

from mail_core.db.session import get_session_factory
from mail_core.mail.domain.enums import ExecutionOrigin
from mail_core.sync.context import (
    AccountFailureKind,
    FailureDomain,
    account_failure_kind,
    classify_failure,
    resolve_sync_context,
    sync_job_payload,
)
from mail_core.mail.storage.models import SyncPlan, WorkerJob
from mail_core.providers.http import PermanentAuthError

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)

_NOW = datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)


def test_execution_origin_column_and_scope_consistency():
    """t090: replaces legacy payload['background'] + sync_context_payload tests.

    Execution lineage now lives on the non-null WorkerJob.execution_origin
    column rather than payload markers, so missing origin fails loudly and
    payload['background'] is ignored.
    """
    Session = get_session_factory()
    fg_id, bg_id = uuid.uuid4(), uuid.uuid4()
    with Session() as session:
        session.add(
            SyncPlan(
                id=fg_id,
                client_request_id="fg",
                mode="delta",
                trigger="manual",
                priority_class="foreground",
                state="queued",
                intent={"scope": {"kind": "account", "account_id": "x"}},
                created_at=_NOW,
            )
        )
        session.add(
            SyncPlan(
                id=bg_id,
                client_request_id="bg",
                mode="delta",
                trigger="manual",
                priority_class="maintenance",
                state="queued",
                intent={"scope": {"kind": "maintenance_all"}},
                created_at=_NOW,
            )
        )
        session.commit()
        assert resolve_sync_context(
            session, WorkerJob(execution_origin=ExecutionOrigin.BACKGROUND, payload={})
        ) == (True, None)
        assert resolve_sync_context(
            session, WorkerJob(execution_origin=ExecutionOrigin.BACKGROUND, payload={"plan_id": str(bg_id)})
        ) == (True, bg_id)
        assert resolve_sync_context(
            session, WorkerJob(execution_origin=ExecutionOrigin.FOREGROUND, payload={"plan_id": str(fg_id)})
        ) == (False, fg_id)
        # The typed origin is authoritative even inside a maintenance plan:
        # a foreground inbox target must stay foreground.
        assert resolve_sync_context(
            session, WorkerJob(execution_origin=ExecutionOrigin.FOREGROUND, payload={"plan_id": str(bg_id)})
        ) == (False, bg_id)
        # Payload markers alone no longer override typed column lineage.
        assert resolve_sync_context(
            session, WorkerJob(execution_origin=ExecutionOrigin.FOREGROUND, payload={"background": True})
        ) == (False, None)
        with pytest.raises(ValueError, match="execution_origin"):
            resolve_sync_context(session, WorkerJob(payload={}))


def test_sync_job_payload_emits_plan_and_target_correlation():
    """t113: jobs carry plan id plus the target ids they execute."""
    rid = uuid.uuid4()
    target_id = str(uuid.uuid4())
    payload = sync_job_payload(plan_id=rid, target_ids=[target_id], folder_id="f")
    assert payload == {"folder_id": "f", "plan_id": str(rid), "target_ids": [target_id]}
    assert "background" not in payload
    assert "request_id" not in payload
    assert sync_job_payload(folder_id="f") == {"folder_id": "f"}


def test_failure_classification_is_structural():
    assert classify_failure(PermanentAuthError("rejected")).domain is FailureDomain.AUTH
    assert classify_failure({"failure_code": "auth"}).domain is FailureDomain.AUTH
    assert classify_failure({"status": 401}).domain is FailureDomain.AUTH
    assert classify_failure({"status": "rate_limited"}).domain is FailureDomain.UNKNOWN
    assert classify_failure(RuntimeError("transient")).domain is FailureDomain.UNKNOWN


def test_account_failure_kind_uses_structural_signals():
    # t087: classification is structural; free-text provider messages are
    # deliberately ignored, so the old free-text "OSError code=..." case was
    # removed rather than kept as a false contract.
    assert account_failure_kind(result=PermanentAuthError("x"), is_background=True) is AccountFailureKind.AUTH
    assert account_failure_kind(result=PermanentAuthError("x"), is_background=False) is AccountFailureKind.AUTH
    assert account_failure_kind(result={"status": "auth_failed"}, is_background=False) is AccountFailureKind.AUTH
    assert account_failure_kind(result=ConnectionError("x"), is_background=False) is AccountFailureKind.TRANSPORT
    assert account_failure_kind(result=ConnectionError("x"), is_background=True) is AccountFailureKind.NONE
    for result in ({"status": "lease_busy"}, {"status": "rate_limited"}, {"status": "provider_error"}):
        assert account_failure_kind(result=result, is_background=True) is AccountFailureKind.NONE
        assert account_failure_kind(result=result, is_background=False) is AccountFailureKind.NONE


def test_factory_does_not_import_dead_host_security_helpers():
    import mail_core.providers.factory as factory

    for name in ("is_private_host", "is_restricted_ip", "private_hosts_allowed"):
        assert not hasattr(factory, name)
    for name in ("is_loopback_host", "reject_microsoft_imap", "validate_imap_host"):
        assert hasattr(factory, name)


def test_background_discovery_skips_inbox_only():
    from mail_core.sync.engine import _should_enqueue_discovered_folder

    assert _should_enqueue_discovered_folder("inbox", background=False) is True
    assert _should_enqueue_discovered_folder("inbox", background=True) is False
    assert _should_enqueue_discovered_folder("sent", background=False) is True
    assert _should_enqueue_discovered_folder("sent", background=True) is True
    assert _should_enqueue_discovered_folder(None, background=True) is True
