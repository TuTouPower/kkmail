"""Sync-layer context lineage and structured failure classification.

Failure domain is a typed property of the failure, never inferred from prose:
producers attach ``failure_code`` to result dicts at the point where a provider
exception is redacted, and exceptions are classified by type/status/errno.
Account health is derived only from that structure.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import ExecutionOrigin, normalize_execution_origin
from mail_core.mail.domain.failures import (
    FailureDomain,
    StructuredFailure,
    coerce_structured_failure,
)

log = logging.getLogger(__name__)


def _coerce_uuid(value: Any) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def sync_job_payload(
    *,
    plan_id: uuid.UUID | str | None = None,
    target_ids: list[str] | None = None,
    folder_id: str | uuid.UUID | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build plan/target correlation fields for a worker job payload.

    ``target_ids`` is a list because deduplicated jobs legitimately serve more
    than one plan target; execution rows record the per-target outcome.
    """
    payload = {key: value for key, value in extra.items() if value is not None}
    if plan_id is not None:
        payload["plan_id"] = str(plan_id)
    if target_ids:
        payload["target_ids"] = list(target_ids)
    if folder_id is not None:
        payload["folder_id"] = str(folder_id)
    return payload


def coalesce_execution_origin(
    current: ExecutionOrigin | str,
    incoming: ExecutionOrigin | str,
) -> ExecutionOrigin:
    """Merge execution origins when jobs coalesce; explicit foreground takes precedence."""
    left = normalize_execution_origin(current)
    right = normalize_execution_origin(incoming)
    if left is ExecutionOrigin.FOREGROUND or right is ExecutionOrigin.FOREGROUND:
        return ExecutionOrigin.FOREGROUND
    return ExecutionOrigin.BACKGROUND


def resolve_sync_context(session: Session, job: Any) -> tuple[bool, uuid.UUID | None]:
    """Resolve background lineage from the typed ``WorkerJob.execution_origin``.

    The typed origin is the single traffic authority: the planner sets it from
    the target's priority class, and dedupe coalescing promotes foreground.
    A plan's class never overrides it (a maintenance plan legitimately owns a
    foreground inbox target). ``plan_id`` is returned only for diagnostics.
    """
    raw_origin = getattr(job, "execution_origin", None)
    if raw_origin is None:
        raise ValueError("worker job missing execution_origin")
    origin = normalize_execution_origin(raw_origin)
    payload = getattr(job, "payload", None)
    plan_id = _coerce_uuid(payload.get("plan_id")) if isinstance(payload, dict) else None
    return origin is ExecutionOrigin.BACKGROUND, plan_id


def execution_origin_for_job(session: Session, job: Any) -> tuple[ExecutionOrigin, uuid.UUID | None]:
    """Return typed ``ExecutionOrigin`` plus linked ``request_id`` for a worker job."""
    is_background, request_id = resolve_sync_context(session, job)
    return (
        ExecutionOrigin.BACKGROUND if is_background else ExecutionOrigin.FOREGROUND,
        request_id,
    )


@dataclass(frozen=True)
class FailureClassification:
    domain: FailureDomain

    @property
    def code(self) -> str:
        return self.domain.value


_UNKNOWN = FailureClassification(FailureDomain.UNKNOWN)
_AUTH = FailureClassification(FailureDomain.AUTH)
_TRANSPORT = FailureClassification(FailureDomain.TRANSPORT)
_CONTROL = FailureClassification(FailureDomain.CONTROL)


def _classify_result_dict(result: Mapping[str, Any]) -> FailureClassification:
    failure_raw = result.get("failure")
    if isinstance(failure_raw, StructuredFailure):
        return FailureClassification(failure_raw.domain)
    if isinstance(failure_raw, Mapping):
        parsed = StructuredFailure.from_dict(failure_raw)
        if parsed is not None:
            return FailureClassification(parsed.domain)
    code = result.get("failure_code")
    if isinstance(code, str):
        try:
            return FailureClassification(FailureDomain(code))
        except ValueError:
            return _UNKNOWN
    status = result.get("status")
    if status == 401 or status == "auth_failed":
        return _AUTH
    if isinstance(status, int) and 500 <= status <= 599:
        return _TRANSPORT
    return _UNKNOWN


def classify_failure(result: Any) -> FailureClassification:
    """Classify a failure from StructuredFailure single source of truth.

    Free-text provider messages are deliberately ignored: they are redacted,
    localized and reused for unrelated errors, so substring matching cannot be
    a classification contract.
    """
    if isinstance(result, StructuredFailure):
        return FailureClassification(result.domain)
    if isinstance(result, BaseException):
        return FailureClassification(StructuredFailure.from_exception(result).domain)
    if isinstance(result, Mapping):
        return _classify_result_dict(result)
    if result == 401:
        return _AUTH
    return _UNKNOWN


def structured_failure_from_outcome(result: Any) -> StructuredFailure:
    """Extract an allowlisted :class:`StructuredFailure` from a handler outcome or exception."""
    if isinstance(result, StructuredFailure):
        return result
    if isinstance(result, BaseException):
        return StructuredFailure.from_exception(result)
    if isinstance(result, Mapping):
        embedded = result.get("failure")
        if isinstance(embedded, StructuredFailure):
            return embedded
        if isinstance(embedded, Mapping):
            parsed = StructuredFailure.from_dict(embedded)
            if parsed is not None:
                return parsed
        err = result.get("error")
        if isinstance(err, StructuredFailure):
            return err
        if isinstance(err, str) and err.strip():
            projected = StructuredFailure.from_text(err)
            if projected.domain is FailureDomain.UNKNOWN:
                classified = _classify_result_dict(result).domain
                if classified is not FailureDomain.UNKNOWN:
                    return StructuredFailure(
                        domain=classified,
                        error_type=projected.error_type,
                        phase=projected.phase,
                        http_status=projected.http_status,
                        errno=projected.errno,
                        socks_reply=projected.socks_reply,
                        retry_after_s=projected.retry_after_s,
                        symbolic_code=projected.symbolic_code,
                        safe_reason=projected.safe_reason,
                    )
            return projected
        status = result.get("status")
        domain = _classify_result_dict(result).domain
        return coerce_structured_failure(str(status) if status is not None else None) if domain is FailureDomain.UNKNOWN else StructuredFailure(domain=domain, error_type="ProviderError")
    return coerce_structured_failure(result)


class AccountFailureKind(StrEnum):
    AUTH = "auth"
    TRANSPORT = "transport"
    NONE = "none"


def account_failure_kind(*, result: Any, is_background: bool) -> AccountFailureKind:
    """Map a failure domain to the account-health action it warrants.

    Auth rejection is global. A transport blip is account-health relevant only
    for foreground work; silent background polling never pollutes state.
    Control-flow and unknown failures leave account health untouched.
    """

    domain = classify_failure(result).domain
    if domain is FailureDomain.AUTH:
        return AccountFailureKind.AUTH
    if domain is FailureDomain.TRANSPORT and not is_background:
        return AccountFailureKind.TRANSPORT
    return AccountFailureKind.NONE
