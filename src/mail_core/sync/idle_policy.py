from __future__ import annotations
import random
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from mail_core import runtime_budget


@dataclass(frozen=True)
class IdleWatcherConfig:
    enabled: bool = True
    quota: int = runtime_budget.DEFAULT_IDLE_QUOTA
    max_duration_s: float = 1680.0
    backoff_base_s: float = 5.0
    backoff_max_s: float = 300.0
    hysteresis_s: float = 300.0
    reconcile_interval_s: float = 15.0
    close_timeout_s: float = 5.0

    @classmethod
    def from_app_config(cls, cfg: Any) -> "IdleWatcherConfig":
        return cls(
            enabled=bool(cfg.idle_enabled),
            quota=int(cfg.idle_quota),
            max_duration_s=float(cfg.idle_max_duration_s),
            backoff_base_s=float(cfg.idle_backoff_base_s),
            backoff_max_s=float(cfg.idle_backoff_max_s),
            hysteresis_s=float(cfg.idle_hysteresis_s),
        )


@dataclass(frozen=True)
class IdleCandidate:
    account_id: uuid.UUID
    folder_id: uuid.UUID
    inbox_latest_arrival_at: datetime | None
    inbox_has_messages: bool
    other_latest_arrival_at: datetime | None
    account_created_at: datetime
    credential_fingerprint: str


def backoff_delay(
    attempt: int, config: IdleWatcherConfig, *, jitter_fraction: float | None = None
) -> float:
    base = min(config.backoff_max_s, config.backoff_base_s * 2**attempt)
    fraction = random.random() if jitter_fraction is None else jitter_fraction
    return base * (1.0 + fraction)


def _epoch(value: datetime | None) -> float:
    return value.timestamp() if value is not None else float("-inf")


def seat_group(candidate: IdleCandidate) -> int:
    return 0 if candidate.inbox_has_messages else 1


def primary_arrival(candidate: IdleCandidate) -> datetime | None:
    if candidate.inbox_has_messages:
        return candidate.inbox_latest_arrival_at
    return candidate.other_latest_arrival_at


def rank_key(candidate: IdleCandidate) -> tuple:
    return (
        seat_group(candidate),
        -_epoch(primary_arrival(candidate)),
        -_epoch(candidate.other_latest_arrival_at),
        -candidate.account_created_at.timestamp(),
        str(candidate.account_id),
    )


def challenger_advantage_s(
    challenger: IdleCandidate, incumbent: IdleCandidate
) -> float:
    if seat_group(challenger) != seat_group(incumbent):
        return float("inf")
    challenger_key = primary_arrival(challenger)
    incumbent_key = primary_arrival(incumbent)
    if challenger_key is None or incumbent_key is None:
        return 0.0
    return (challenger_key - incumbent_key).total_seconds()


def select_idle_holders(
    candidates: list[IdleCandidate],
    *,
    current_holders: set[uuid.UUID],
    quota: int,
    hysteresis_s: float,
    now: datetime,
) -> set[uuid.UUID]:
    ranked = sorted(candidates, key=rank_key)
    by_id = {c.account_id: c for c in ranked}
    rank_pos = {c.account_id: pos for pos, c in enumerate(ranked)}
    selected: set[uuid.UUID] = {c.account_id for c in ranked[:quota]}
    for incumbent in ranked:
        if (
            incumbent.account_id not in current_holders
            or incumbent.account_id in selected
        ):
            continue
        challengers = [aid for aid in selected if aid not in current_holders]
        if not challengers:
            break
        weakest = max(challengers, key=lambda aid: rank_pos[aid])
        advantage = challenger_advantage_s(by_id[weakest], incumbent)
        if advantage <= hysteresis_s:
            selected.discard(weakest)
            selected.add(incumbent.account_id)
    return selected
