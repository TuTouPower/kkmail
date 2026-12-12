"""t095 unit contracts updated for t0243: runtime budget (no LISTEN
connections), readiness cache over the in-process coordinator, idle quota.

No database dependency; runs in the fast unit gate.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

from mail_core import runtime_budget
from mail_core.config.models import MailCoreConfig
from mail_core.readiness import ReadinessProbe


def test_single_runtime_budget_is_the_source_of_defaults():
    assert MailCoreConfig().db_pool_size == runtime_budget.DEFAULT_DB_POOL_SIZE
    assert MailCoreConfig().db_max_overflow == runtime_budget.DEFAULT_DB_MAX_OVERFLOW
    assert MailCoreConfig().total_slots == runtime_budget.DEFAULT_TOTAL_SLOTS
    assert MailCoreConfig().idle_quota == runtime_budget.DEFAULT_IDLE_QUOTA
    assert runtime_budget.DEFAULT_DB_POOL_SIZE <= 4
    assert runtime_budget.DEFAULT_IDLE_QUOTA <= 8
    assert runtime_budget.MAX_CLIENT_CONNECTIONS >= (
        runtime_budget.DEFAULT_DB_POOL_SIZE + runtime_budget.DEFAULT_DB_MAX_OVERFLOW
    )
    assert runtime_budget.MAX_CLIENT_CONNECTIONS + runtime_budget.DEFAULT_TOTAL_SLOTS <= 40


def test_readiness_cache_ttl_and_coordinator_signal():
    probe = ReadinessProbe(ttl_s=0.1)
    assert probe.cached_worker_active() is None
    snap = probe.snapshot(schema_revision="20261212_0002", coordinator_active=True)
    assert snap.coordinator_active is True
    assert snap.worker_active is True
    assert probe.cached_worker_active() is True
    time.sleep(0.12)
    assert probe.cached_worker_active() is None
    probe.invalidate()
    assert probe.cached_worker_active() is None


def test_ac003_idle_threads_bounded_by_quota_not_account_count():
    import uuid as _uuid

    from mail_core.sync.idle_policy import IdleCandidate, select_idle_holders

    now = datetime.now(timezone.utc)
    candidates = [
        IdleCandidate(
            account_id=_uuid.uuid4(),
            folder_id=_uuid.uuid4(),
            inbox_latest_arrival_at=now,
            inbox_has_messages=True,
            other_latest_arrival_at=None,
            account_created_at=now,
            credential_fingerprint=f"fp-{i}",
        )
        for i in range(50)
    ]
    holders = select_idle_holders(
        candidates,
        current_holders=set(),
        quota=runtime_budget.DEFAULT_IDLE_QUOTA,
        hysteresis_s=300.0,
        now=now,
    )
    assert len(holders) <= runtime_budget.DEFAULT_IDLE_QUOTA
    assert len(holders) * 2 <= 2 * runtime_budget.DEFAULT_IDLE_QUOTA


def test_ac006_business_transactions_stay_synchronous():
    repo_root = Path(__file__).resolve().parents[2]
    src = repo_root / "src/mail_core"
    offenders: list[str] = []
    for path in src.rglob("*.py"):
        if "test" in path.name:
            continue
        text = path.read_text(errors="ignore")
        if "synchronous_commit" in text and "off" in text:
            offenders.append(str(path.relative_to(repo_root)))
    assert offenders == [], f"async commit in business path: {offenders}"


def test_ac006_checkpoint_tuning_contract():
    repo_root = Path(__file__).resolve().parents[2]
    compose = (repo_root / "docker-compose.embedded.yml").read_text()
    assert "checkpoint_timeout=15min" in compose
    assert "synchronous_commit=off" not in compose
