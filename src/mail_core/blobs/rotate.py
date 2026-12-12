from __future__ import annotations
import logging
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from mail_core.blobs.archive import blob_root
from mail_core.blobs.crypto import (
    Keyring,
    iter_unwrap,
    iter_wrap,
    load_keyring_from_env,
    read_key_version,
)
from mail_core.blobs.private_fs import fsync_dir, make_private_dir
from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import CredentialSecret, MessageBlob

log = logging.getLogger("mail_core.blobs.rotate")
_CRED_HKDF_INFO = b"kkmail/credential-store/v1"


def _cred_key(keyring: Keyring, version: int) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=_CRED_HKDF_INFO
    ).derive(keyring.get(version))


def _rewrap_credential_secrets(
    session: Session, keyring: Keyring, target_version: int
) -> int:
    from mail_core.security.credentials import credential_lock_key

    refs = list(
        session.scalars(
            select(CredentialSecret.ref)
            .where(CredentialSecret.key_version != target_version)
            .order_by(CredentialSecret.ref)
        ).all()
    )
    is_pg = session.get_bind().dialect.name == "postgresql"
    rewrapped = 0
    for ref in refs:
        if is_pg:
            session.execute(
                select(func.pg_advisory_xact_lock(credential_lock_key(ref)))
            )
        secret = session.scalars(
            select(CredentialSecret)
            .where(CredentialSecret.ref == ref)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()
        if secret is None or secret.key_version == target_version:
            continue
        pt = AESGCM(_cred_key(keyring, secret.key_version)).decrypt(
            secret.nonce, secret.ciphertext, secret.ref.encode()
        )
        new_nonce = os.urandom(12)
        secret.ciphertext = AESGCM(_cred_key(keyring, target_version)).encrypt(
            new_nonce, pt, secret.ref.encode()
        )
        secret.nonce = new_nonce
        secret.key_version = target_version
        rewrapped += 1
    session.flush()
    return rewrapped


def _count_old_credential_secrets(session: Session, target_version: int) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(CredentialSecret)
            .where(CredentialSecret.key_version != target_version)
        )
        or 0
    )


def _count_old_blob_files(
    paths: list[Path], target_version: int, errors: list[str]
) -> int:
    remaining = 0
    for path in sorted(paths):
        try:
            with path.open("rb") as fh:
                if read_key_version(fh) != target_version:
                    remaining += 1
        except Exception as exc:
            err = f"{path}: {type(exc).__name__}: {exc}"
            if err not in errors:
                errors.append(err)
    return remaining


@dataclass(frozen=True, slots=True)
class RewrapResult:
    scanned: int
    rewritten: int
    already_current: int
    errors: list[str]
    remaining_old_version_blobs: int = 0
    remaining_old_version_credentials: int | None = None
    credential_secrets_rewrapped: int = 0
    credential_secrets_committed: bool = False
    truncated: int = 0
    credential_secrets_pending_commit: bool = False

    @property
    def safe_to_retire_old_keys(self) -> bool:
        return (
            not self.errors
            and self.remaining_old_version_blobs == 0
            and (self.remaining_old_version_credentials == 0)
            and self.credential_secrets_committed
        )

    @property
    def safe_to_retire_after_caller_commit(self) -> bool:
        return (
            not self.errors
            and self.remaining_old_version_blobs == 0
            and (self.remaining_old_version_credentials == 0)
            and self.credential_secrets_pending_commit
        )


def rewrap_blob_file(
    path: Path, *, keyring: Keyring, target_version: int | None = None
) -> tuple[bool, int]:
    target = target_version if target_version is not None else keyring.active_version
    with path.open("rb") as fh:
        old_ver = read_key_version(fh)
    if old_ver == target:
        return (False, old_ver)
    make_private_dir(path.parent)
    tmp = path.with_name(f"{path.name}.rewrap-{uuid.uuid4().hex}")
    created = False
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 384)
        created = True
        try:
            os.fchmod(fd, 384)
        except (AttributeError, OSError):
            pass
        with path.open("rb") as src, os.fdopen(fd, "wb") as dst:
            for piece in iter_wrap(
                iter_unwrap(src, keyring=keyring), keyring=keyring, key_version=target
            ):
                dst.write(piece)
            dst.flush()
            os.fsync(dst.fileno())
        tmp.replace(path)
        fsync_dir(path.parent)
    finally:
        if created:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return (True, target)


def _sync_key_version(session: Session, digest: str, ver: int) -> None:
    for row in session.scalars(
        select(MessageBlob).where(MessageBlob.content_sha256 == digest)
    ):
        if int(row.key_version) != ver:
            row.key_version = ver
    session.flush()


def rewrap_all_blobs(
    *,
    root: Path | None = None,
    keyring: Keyring | None = None,
    target_version: int | None = None,
    session: Session | None = None,
    limit: int | None = None,
) -> RewrapResult:
    keyring = keyring or load_keyring_from_env()
    target = target_version if target_version is not None else keyring.active_version
    root = Path(root or blob_root())
    rewritten = already = 0
    errors: list[str] = []
    paths: list[Path] = []
    current_paths: list[Path] = []
    scan_error_paths: list[Path] = []
    for path in sorted(root.rglob("*.blob")):
        try:
            with path.open("rb") as fh:
                version = read_key_version(fh)
        except Exception as exc:
            scan_error_paths.append(path)
            err = f"{path}: {type(exc).__name__}: {exc}"
            if err not in errors:
                errors.append(err)
            continue
        if version == target:
            already += 1
            current_paths.append(path)
        else:
            paths.append(path)
    truncated_paths = paths[limit:] if limit is not None else []
    if limit is not None:
        paths = paths[:limit]
    scanned = already + len(scan_error_paths) + len(paths) + len(truncated_paths)
    all_paths = current_paths + paths
    current_set = set(current_paths)
    own_session = session is None
    db_sync = True
    SessionFactory = None
    if own_session:
        if not os.environ.get("MAIL_CORE_DATABASE_URL"):
            db_sync = False
        else:
            try:
                SessionFactory = get_session_factory()
            except Exception:
                db_sync = False
    failed_paths: list[Path] = []
    for path in all_paths:
        try:
            changed, ver = rewrap_blob_file(
                path, keyring=keyring, target_version=target
            )
            if changed:
                rewritten += 1
            elif path not in current_set:
                already += 1
            digest = path.stem
            if len(digest) != 64 or not db_sync:
                continue
            if own_session and SessionFactory is not None:
                with SessionFactory() as sess:
                    _sync_key_version(sess, digest, ver)
                    sess.commit()
            elif session is not None:
                _sync_key_version(session, digest, ver)
        except Exception as exc:
            failed_paths.append(path)
            errors.append(f"{path}: {type(exc).__name__}: {exc}")
    remaining_old_blobs = len(truncated_paths) + _count_old_blob_files(
        failed_paths + scan_error_paths, target, errors
    )
    cred_rewrapped = 0
    cred_committed = False
    cred_pending = False
    if db_sync and (not errors) and (remaining_old_blobs == 0):
        try:
            if own_session and SessionFactory is not None:
                with SessionFactory() as sess:
                    cred_rewrapped = _rewrap_credential_secrets(sess, keyring, target)
                    sess.commit()
                cred_committed = True
            elif session is not None:
                cred_rewrapped = _rewrap_credential_secrets(session, keyring, target)
                cred_pending = True
        except Exception as exc:
            errors.append(f"credential_secrets: {type(exc).__name__}: {exc}")
    remaining_old_creds: int | None = None
    if db_sync:
        try:
            if own_session and SessionFactory is not None:
                with SessionFactory() as sess:
                    remaining_old_creds = _count_old_credential_secrets(sess, target)
            elif session is not None:
                remaining_old_creds = _count_old_credential_secrets(session, target)
        except Exception as exc:
            errors.append(
                f"credential_secrets verification: {type(exc).__name__}: {exc}"
            )
    return RewrapResult(
        scanned=scanned,
        rewritten=rewritten,
        already_current=already,
        errors=errors,
        remaining_old_version_blobs=remaining_old_blobs,
        remaining_old_version_credentials=remaining_old_creds,
        credential_secrets_rewrapped=cred_rewrapped,
        credential_secrets_committed=cred_committed,
        truncated=len(truncated_paths),
        credential_secrets_pending_commit=cred_pending,
    )


def run_rewrap(*, target_version: int | None = None, limit: int | None = None) -> dict:
    r = rewrap_all_blobs(target_version=target_version, limit=limit)
    return {
        "scanned": r.scanned,
        "rewritten": r.rewritten,
        "already_current": r.already_current,
        "errors": r.errors,
        "remaining_old_version_blobs": r.remaining_old_version_blobs,
        "remaining_old_version_credentials": r.remaining_old_version_credentials,
        "credential_secrets_rewrapped": r.credential_secrets_rewrapped,
        "credential_secrets_committed": r.credential_secrets_committed,
        "credential_secrets_pending_commit": r.credential_secrets_pending_commit,
        "truncated": r.truncated,
        "safe_to_retire_old_keys": r.safe_to_retire_old_keys,
        "safe_to_retire_after_caller_commit": r.safe_to_retire_after_caller_commit,
    }
