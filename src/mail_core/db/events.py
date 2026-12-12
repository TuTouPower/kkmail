"""Session transaction hooks (t0243).

On outermost commit: publish staged bus events and submit staged coordinator
tasks. On rollback: discard both. This replaces the former before_commit
NOTIFY wake-ups for the DB outbox/worker_jobs tables.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

log = logging.getLogger("mail_core.db.events")


def _on_after_commit(session: Session) -> None:
    from mail_core.realtime.events import (
        PENDING_EVENTS_KEY,
        PENDING_TASKS_KEY,
        publish_pending_events,
    )

    # Tracker settlements first: they may stage follow-up tasks/events.
    # The committed session cannot emit SQL, so process them on a fresh one.
    if isinstance(getattr(session, "info", None), dict):
        settlements = session.info.pop("_pending_tracker_settlements", []) or []
        if settlements:
            settle_session = None
            try:
                settle_session = Session(bind=session.get_bind())
                for _job, _outcome, _result in settlements:
                    try:
                        from mail_core.mail.application.sync_plans import (
                            get_sync_plan_tracker,
                        )

                        get_sync_plan_tracker().on_task_finished(
                            settle_session, _job, outcome=_outcome, result=_result
                        )
                    except Exception:
                        log.exception(
                            "sync plan tracker settlement failed after commit"
                        )
                settle_session.commit()
            except Exception:
                log.exception(
                    "sync plan tracker settlement session failed after commit"
                )
                if settle_session is not None:
                    try:
                        settle_session.rollback()
                    except Exception:
                        pass
            finally:
                if settle_session is not None:
                    settle_session.close()
    try:
        publish_pending_events(session)
    except Exception:
        log.exception("failed to publish committed bus events")
    try:
        from mail_core.sync.jobs import discard_pending_merges

        discard_pending_merges(session)
    except Exception:
        log.exception("failed to discard committed pool-merge snapshots")
    tasks = []
    if isinstance(getattr(session, "info", None), dict):
        tasks = session.info.pop(PENDING_TASKS_KEY, []) or []
    if tasks:
        try:
            from mail_core.sync.coordinator import get_coordinator_pool

            pool = get_coordinator_pool()
            for task in tasks:
                pool.submit(task)
        except Exception:
            log.exception("failed to submit committed coordinator tasks")


def _on_after_rollback(session: Session) -> None:
    from mail_core.realtime.events import PENDING_EVENTS_KEY, PENDING_TASKS_KEY

    try:
        if session.in_nested_transaction():
            return
    except Exception:
        pass
    if isinstance(getattr(session, "info", None), dict):
        session.info.pop(PENDING_EVENTS_KEY, None)
        session.info.pop("_pending_tracker_settlements", None)
        # Tasks staged in a rolled-back transaction must not run; drop
        # them. Pool tasks merged/flushed before the rollback are undone
        # from the snapshots recorded at enqueue/flush time.
        session.info.pop(PENDING_TASKS_KEY, None)
        try:
            from mail_core.sync.jobs import restore_pending_merges

            restore_pending_merges(session)
        except Exception:
            log.exception("failed to restore pool merges after rollback")


_installed = False


def install_session_wake_hooks(session_cls_or_factory: Any = Session) -> None:
    global _installed
    if _installed:
        return
    event.listen(session_cls_or_factory, "after_commit", _on_after_commit)
    event.listen(session_cls_or_factory, "after_rollback", _on_after_rollback)
    _installed = True
