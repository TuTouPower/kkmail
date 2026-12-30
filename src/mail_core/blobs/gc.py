from __future__ import annotations
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from mail_core.blobs.archive import blob_root
from mail_core.blobs.quota import acquire_blob_digest_lock
from mail_core.blobs.store import BlobStore
from mail_core.mail.storage.models import Attachment, Message, MessageBlob, OutgoingFile

log = logging.getLogger("mail_core.blobs.gc")
_GC_RECONCILE_BATCH_SIZE = 1000


@dataclass(frozen=True, slots=True)
class GcResult:
    marked: int
    deleted: int
    skipped_cooloff: int
    paths_to_unlink: tuple[Path, ...] = ()
    would_delete: int = 0
    skipped_invalid: int = 0


def mark_unreferenced_blobs(session: Session, *, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    marked = 0
    last_id = None
    while True:
        query = (
            select(MessageBlob).order_by(MessageBlob.id).limit(_GC_RECONCILE_BATCH_SIZE)
        )
        if last_id is not None:
            query = query.where(MessageBlob.id > last_id)
        blobs = list(session.scalars(query).all())
        if not blobs:
            break
        blob_ids = [b.id for b in blobs]
        link_counts = dict(
            session.execute(
                select(Message.raw_blob_id, func.count())
                .where(Message.raw_blob_id.in_(blob_ids))
                .group_by(Message.raw_blob_id)
            ).all()
        )
        att_counts = dict(
            session.execute(
                select(Attachment.blob_id, func.count())
                .where(
                    Attachment.blob_id.in_(blob_ids), Attachment.blob_id.is_not(None)
                )
                .group_by(Attachment.blob_id)
            ).all()
        )
        draft_counts = dict(session.execute(
            select(OutgoingFile.blob_id, func.count())
            .where(OutgoingFile.blob_id.in_(blob_ids))
            .group_by(OutgoingFile.blob_id)
        ).all())
        for blob in blobs:
            n = sum(counts.get(blob.id, 0) for counts in (link_counts, att_counts, draft_counts))
            changed = False
            if int(blob.ref_count) != n:
                blob.ref_count = n
                changed = True
            if n <= 0 and blob.gc_eligible_at is None:
                blob.gc_eligible_at = now
                changed = True
            elif n > 0 and blob.gc_eligible_at is not None:
                blob.gc_eligible_at = None
                changed = True
            if changed:
                marked += 1
        last_id = blobs[-1].id
        session.commit()
    return marked


def sweep_expired_blobs(
    session: Session,
    *,
    cool_off: timedelta = timedelta(hours=24),
    now: datetime | None = None,
    root: Path | None = None,
    dry_run: bool = False,
) -> GcResult:
    now = now or datetime.now(timezone.utc)
    root = root or blob_root()
    marked = 0 if dry_run else mark_unreferenced_blobs(session, now=now)
    deleted = would_delete = skipped = skipped_invalid = 0
    paths: list[Path] = []
    try:
        store: BlobStore | None = BlobStore(root)
    except Exception:
        store = None
    last_id = None
    while True:
        query = (
            select(MessageBlob)
            .where(MessageBlob.ref_count <= 0)
            .order_by(MessageBlob.id)
            .limit(_GC_RECONCILE_BATCH_SIZE)
        )
        if last_id is not None:
            query = query.where(MessageBlob.id > last_id)
        blobs = list(session.scalars(query).all())
        if not blobs:
            break
        for blob in blobs:
            age_base = blob.gc_eligible_at or blob.created_at
            if age_base.tzinfo is None:
                age_base = age_base.replace(tzinfo=timezone.utc)
            if now - age_base < cool_off:
                skipped += 1
                continue
            if store is None:
                skipped_invalid += 1
                continue
            try:
                path = store.path_for(blob.content_sha256)
            except Exception:
                skipped_invalid += 1
                continue
            if dry_run:
                would_delete += 1
                continue
            paths.append(path)
            session.delete(blob)
            deleted += 1
        last_id = blobs[-1].id
        session.flush()
        if not dry_run:
            session.commit()
    return GcResult(
        marked=marked,
        deleted=deleted,
        skipped_cooloff=skipped,
        paths_to_unlink=tuple(paths),
        would_delete=would_delete,
        skipped_invalid=skipped_invalid,
    )


def _unlink_gc_paths_detailed(
    paths: tuple[Path, ...] | list[Path],
    *,
    session: Session | None = None,
    committed_digests: set[str] | frozenset[str] | None = None,
    root: Path | None = None,
) -> tuple[int, int]:
    root = Path(root or blob_root()).resolve()
    if not root.is_dir():
        return (0, 0)
    try:
        store = BlobStore(root)
    except Exception:
        return (0, 0)
    validated_paths: list[tuple[Path, str]] = []
    symlink_orphans = 0
    for raw_path in paths:
        path = Path(raw_path)
        if path.is_symlink():
            symlink_orphans += 1
            log.warning("gc skipped symlink orphan: %s", path)
            continue
        if not path.is_file():
            continue
        digest = path.stem.lower()
        try:
            if path.resolve() != store.path_for(digest):
                continue
        except Exception:
            continue
        validated_paths.append((path, digest))
    if session is not None and committed_digests is None:
        return (0, symlink_orphans)
    if committed_digests is not None:
        asserted = {str(d).lower() for d in committed_digests}
        validated_paths = [(p, d) for p, d in validated_paths if d in asserted]
    if not validated_paths:
        return (0, symlink_orphans)
    n = 0
    own_session = None
    if session is None:
        try:
            from mail_core.db.session import get_session_factory

            own_session = get_session_factory()()
            check_session: Session | None = own_session
        except Exception:
            check_session = None
    else:
        check_session = session
    try:
        for path, digest in validated_paths:
            if check_session is None:
                continue
            try:
                if own_session is not None:
                    with own_session.begin():
                        acquire_blob_digest_lock(own_session, digest)
                        live_refs = (
                            own_session.scalar(
                                select(func.count())
                                .select_from(MessageBlob)
                                .where(MessageBlob.content_sha256 == digest)
                            )
                            or 0
                        )
                        if int(live_refs) == 0:
                            path.unlink(missing_ok=True)
                            n += 1
                else:
                    acquire_blob_digest_lock(check_session, digest)
                    live_refs = (
                        check_session.scalar(
                            select(func.count())
                            .select_from(MessageBlob)
                            .where(MessageBlob.content_sha256 == digest)
                        )
                        or 0
                    )
                    if int(live_refs) == 0:
                        path.unlink(missing_ok=True)
                        n += 1
            except Exception as exc:
                log.warning("gc unlink skipped %s: %s", path, exc)
    finally:
        if own_session is not None:
            own_session.close()
    return (n, symlink_orphans)


def unlink_gc_paths(
    paths: tuple[Path, ...] | list[Path],
    *,
    session: Session | None = None,
    committed_digests: set[str] | frozenset[str] | None = None,
    root: Path | None = None,
) -> int:
    unlinked, _ = _unlink_gc_paths_detailed(
        paths, session=session, committed_digests=committed_digests, root=root
    )
    return unlinked


def run_gc_blobs(*, cool_off_hours: float = 24.0, dry_run: bool = False) -> dict:
    from mail_core.db.session import get_session_factory

    with get_session_factory()() as session:
        result = sweep_expired_blobs(
            session, cool_off=timedelta(hours=cool_off_hours), dry_run=dry_run
        )
        paths = result.paths_to_unlink
        if dry_run:
            session.rollback()
        else:
            session.commit()
    unlinked, symlink_orphans = (
        (0, 0)
        if dry_run
        else _unlink_gc_paths_detailed(
            paths, committed_digests={Path(p).stem.lower() for p in paths}
        )
    )
    return {
        "status": "ok",
        "marked": result.marked,
        "deleted": result.deleted,
        "would_delete": result.would_delete,
        "skipped": result.skipped_cooloff,
        "skipped_invalid": result.skipped_invalid,
        "unlinked": unlinked,
        "symlink_orphans": symlink_orphans,
        "dry_run": dry_run,
    }
