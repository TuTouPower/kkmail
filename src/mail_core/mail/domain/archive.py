from __future__ import annotations

from collections import deque

from mail_core.mail.domain.enums import ArchiveState

ARCHIVE_TRANSITIONS: dict[ArchiveState, frozenset[ArchiveState]] = {
    ArchiveState.METADATA_SYNCED: frozenset({ArchiveState.ARCHIVE_PENDING}),
    ArchiveState.ARCHIVE_PENDING: frozenset(
        {
            ArchiveState.ARCHIVE_IN_PROGRESS,
            ArchiveState.ARCHIVE_PAUSED_QUOTA,
            ArchiveState.ARCHIVE_FAILED,
        }
    ),
    ArchiveState.ARCHIVE_IN_PROGRESS: frozenset(
        {
            ArchiveState.ARCHIVE_COMPLETE,
            ArchiveState.ARCHIVE_PENDING,
            ArchiveState.ARCHIVE_PAUSED_QUOTA,
            ArchiveState.ARCHIVE_FAILED,
        }
    ),
    ArchiveState.ARCHIVE_PAUSED_QUOTA: frozenset({ArchiveState.ARCHIVE_PENDING}),
    ArchiveState.ARCHIVE_FAILED: frozenset({ArchiveState.ARCHIVE_PENDING}),
    ArchiveState.ARCHIVE_COMPLETE: frozenset(),
}


class IllegalArchiveTransition(ValueError):
    pass


def can_transition(current: ArchiveState, new: ArchiveState) -> bool:
    return new in ARCHIVE_TRANSITIONS.get(current, frozenset())


def assert_transition(current: ArchiveState, new: ArchiveState) -> None:
    if not can_transition(current, new):
        raise IllegalArchiveTransition(f"{current} -> {new} is not allowed")


def transition_archive_state(current: str | ArchiveState, new: ArchiveState) -> str:
    """Resolve ``new`` value walking the allowed-transition graph (BFS).

    Inlined archive_state lives on messages; callers use this to move across
    intermediate states (e.g. metadata_synced -> archive_pending ->
    archive_paused_quota) without a persisted in-progress row.
    """
    try:
        cur = ArchiveState(current)
    except ValueError as exc:
        raise IllegalArchiveTransition(f"unknown archive state {current!r}") from exc
    if cur is new:
        return new.value
    queue: deque[tuple[ArchiveState, list[ArchiveState]]] = deque([(cur, [])])
    seen = {cur}
    while queue:
        node, path = queue.popleft()
        for nxt in ARCHIVE_TRANSITIONS.get(node, frozenset()):
            if nxt is new:
                return new.value
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, [*path, nxt]))
    raise IllegalArchiveTransition(f"{cur} -> {new} is not allowed")


def apply_transition(row, new: ArchiveState) -> None:
    """Legacy row-based helper retained for compatibility (row.state)."""
    try:
        current = ArchiveState(row.state)
    except ValueError as exc:
        raise IllegalArchiveTransition(f"unknown archive state {row.state!r}") from exc
    assert_transition(current, new)
    row.state = new.value
