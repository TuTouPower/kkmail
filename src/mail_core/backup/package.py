from __future__ import annotations
import errno
import hashlib
import ipaddress
import json
import logging
import math
import os
import shutil
import stat
import subprocess
import tarfile
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from urllib.parse import quote, unquote, urlparse, urlunparse
from sqlalchemy.engine import make_url
from mail_core.backup.crypto import (
    BackupCryptoError,
    decrypt_file,
    encrypt_file,
    load_backup_key,
    load_backup_keyring,
)
from mail_core.blobs.archive import blob_root
from mail_core.blobs.crypto import (
    MAGIC as _BLOB_MAGIC,
    BlobCryptoError,
    iter_unwrap,
    load_keyring_from_env,
)
from mail_core.blobs.private_fs import (
    fsync_dir as _fsync_dir,
    make_private_chain,
    make_private_dir as _shared_make_private_dir,
    safe_rmtree as _safe_rmtree,
    set_private_file as _set_private_file,
)
from mail_core.db.session import database_url

log = logging.getLogger("mail_core.backup")
_MANIFEST_FILENAME = "MANIFEST.json"
_MANIFEST_CHECKSUM_FILENAME = "MANIFEST.sha256"
_SQL_STUB_METHOD = "sql_stub"
_MANIFEST_BLOB_LOGICAL_NAME = "blobs"
_PLAIN_MEMBER_ALLOWLIST = frozenset({"postgres.dump", "blobs.tar"})
_OUTER_MEMBER_ALLOWLIST = frozenset({"backup.kkbak"}) | {
    f"plain/{m}" for m in _PLAIN_MEMBER_ALLOWLIST
}
_INNER_TAR_ALLOWLIST = _PLAIN_MEMBER_ALLOWLIST | {
    _MANIFEST_FILENAME,
    _MANIFEST_CHECKSUM_FILENAME,
}
_RESTORE_OPERATION_LOG_FILENAME = ".restore_operation.json"
_RESTORE_STAGING_PREFIX = ".restore_staging_"
_RESTORE_OPERATION_LOG_KEYS = (
    "operation_id",
    "package_digest",
    "target_paths",
    "database_identity",
    "stage",
)
_CLEANUP_ELIGIBLE_RESTORE_STAGES = frozenset({"staging", "db_failed"})
_RESTORE_REQUIRED_TABLES = frozenset(
    {
        "accounts",
        "messages",
        "message_bodies",
        "message_blobs",
        "attachments",
    }
)


@dataclass(frozen=True, slots=True)
class BackupManifest:
    created_at: str
    database_url_redacted: str
    blob_root: str
    members: dict[str, dict[str, str | int]]
    encrypted: bool = False
    backup_key_version: int | None = None
    note: str = "Encrypt with MAIL_CORE_BACKUP_KEY (separate from blob keys) before offsite copy."
    source_database_identity: dict[str, str | int | None] | None = None


@dataclass(frozen=True, slots=True)
class RestoreVerifyResult:
    ok: bool
    members_checked: int
    errors: list[str]
    backup_key_version: int | None = None


@dataclass(frozen=True, slots=True)
class DatabaseIdentity:
    system_identifier: str | None
    database_oid: int | None
    database_name: str


@dataclass(frozen=True, slots=True)
class RestoreResult:
    ok: bool
    database_restored: bool
    blobs_restored: int
    duration_seconds: float
    package_size_bytes: int
    errors: list[str]
    operation_id: str = ""
    stage: str = ""


class PgDumpError(RuntimeError):
    pass


class RestoreCommitUncertainError(RuntimeError):
    pass


def _timeout_from_env(name: str, default: float = 300.0) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        log.warning("invalid %s=%r; falling back to %ss timeout", name, raw, default)
        return default
    if not math.isfinite(value) or value <= 0:
        log.warning("invalid %s=%r; falling back to %ss timeout", name, raw, default)
        return default
    return value


def _redact_url(url: str) -> str:
    try:
        parsed = make_url(url)
    except Exception:
        return "***"
    database = parsed.database or ""
    if not database and (not parsed.host):
        return "***"
    scheme = parsed.drivername.split("+", 1)[0] if parsed.drivername else "postgresql"
    identity = f"{parsed.drivername}://{parsed.username or ''}@{parsed.host or ''}:{parsed.port or ''}/{database}"
    return f"{scheme}://***@***/{database}#sha256:{hashlib.sha256(identity.encode('utf-8')).hexdigest()[:12]}"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _make_private_dir(path: Path, *, strict: bool = False) -> Path:
    if path.is_symlink():
        raise BackupCryptoError(f"refusing to use symlink as private workspace: {path}")
    return _shared_make_private_dir(path, strict=strict)


def _atomic_swap_dir(staging_dir: Path, dest: Path) -> None:
    old_dir = dest.parent / f".old_{dest.name}_{uuid.uuid4().hex}"
    if dest.exists():
        if dest.is_symlink():
            raise RuntimeError(f"refusing existing destination as symlink: {dest}")
        dest.rename(old_dir)
    try:
        staging_dir.rename(dest)
        if old_dir.exists():
            _safe_rmtree(old_dir)
    except Exception:
        if old_dir.exists():
            old_dir.rename(dest)
        raise


@contextmanager
def _backup_destination_lock(dest: Path) -> Iterator[None]:
    lock_path = dest.with_name(f".{dest.name}.lock")
    if lock_path.is_symlink():
        raise RuntimeError(f"refusing backup lock symlink: {lock_path}")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 384)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise RuntimeError(f"refusing non-file backup lock: {lock_path}")
        timeout = _timeout_from_env("MAIL_CORE_BACKUP_LOCK_TIMEOUT")
        deadline = time.monotonic() + timeout
        os.fchmod(fd, 384)
        import fcntl

        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                    raise
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        f"timed out after {timeout:g}s waiting for backup destination lock: {lock_path}"
                    )
                log.info("waiting for backup destination lock: %s", lock_path)
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _ensure_backup_key_separate_from_blobs(backup_key: bytes) -> None:
    if not (
        os.environ.get("MAIL_CORE_BLOB_KEYS") or os.environ.get("MAIL_CORE_BLOB_KEY_V1")
    ):
        return
    try:
        blob_keyring = load_keyring_from_env()
    except BlobCryptoError as exc:
        raise BackupCryptoError(
            f"cannot validate backup key separation: {exc}"
        ) from exc
    if backup_key in blob_keyring.keys.values():
        raise BackupCryptoError("backup key must differ from blob keys")


def _libpq_dsn_and_password(url: str) -> tuple[str, str | None]:
    dsn = url
    for pfx, repl in (
        ("postgresql+psycopg://", "postgresql://"),
        ("postgres+psycopg://", "postgres://"),
    ):
        if dsn.startswith(pfx):
            dsn = repl + dsn[len(pfx) :]
            break
    parsed = urlparse(dsn)
    password = unquote(parsed.password) if parsed.password is not None else None
    if password is None:
        return (dsn, None)
    user = unquote(parsed.username) if parsed.username else ""
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    userinfo = quote(user, safe="") if user else ""
    auth = f"{userinfo}@" if userinfo or user else ""
    host_part = (
        f"[{host}]" if host and ":" in host and (not host.startswith("[")) else host
    )
    return (
        urlunparse(
            (
                parsed.scheme,
                f"{auth}{host_part}{port}",
                parsed.path,
                parsed.params,
                parsed.query,
                parsed.fragment,
            )
        ),
        password,
    )


def _restore_database_identity(url: str) -> tuple[str, str, int, str]:
    try:
        parsed = make_url(url)
    except Exception:
        raise RuntimeError(
            "refusing to restore with an invalid PostgreSQL URL"
        ) from None
    scheme = parsed.drivername.lower().split("+", 1)[0]
    if scheme not in {"postgres", "postgresql"}:
        raise RuntimeError("refusing to restore with a non-PostgreSQL URL")
    if {k.lower() for k in parsed.query} & {
        "host",
        "hostaddr",
        "port",
        "dbname",
        "database",
        "user",
        "service",
        "servicefile",
    }:
        raise RuntimeError(
            "refusing to restore with identity-changing URL query parameters"
        )
    if not parsed.host or not parsed.database:
        raise RuntimeError("refusing to restore with an incomplete PostgreSQL URL")
    host = parsed.host.strip().rstrip(".")
    if "," in host:
        raise RuntimeError("refusing to restore with a multi-host PostgreSQL URL")
    try:
        host = ipaddress.ip_address(host).compressed.lower()
    except ValueError:
        try:
            host = host.encode("idna").decode("ascii").lower()
        except UnicodeError:
            raise RuntimeError(
                "refusing to restore with an invalid PostgreSQL host"
            ) from None
    try:
        port = parsed.port or 5432
    except ValueError:
        raise RuntimeError(
            "refusing to restore with an invalid PostgreSQL port"
        ) from None
    if host in {"localhost", "127.0.0.1", "::1"}:
        host = "127.0.0.1"
    return ("postgresql", host, port, parsed.database)


def _pg_connect(url: str):
    dsn, password = _libpq_dsn_and_password(url)
    import psycopg

    kw: dict = {"autocommit": True, "connect_timeout": 5}
    if password is not None:
        kw["password"] = password
    return psycopg.connect(dsn, **kw)


def _read_database_identity(url: str) -> DatabaseIdentity:
    try:
        with _pg_connect(url) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT oid, datname FROM pg_database WHERE datname = current_database()"
            )
            row = cur.fetchone()
            if not row:
                raise RuntimeError(
                    "failed to query database identity: current_database not found"
                )
            sys_id = None
            try:
                cur.execute("SELECT system_identifier::text FROM pg_control_system()")
                sys_row = cur.fetchone()
                if sys_row:
                    sys_id = str(sys_row[0])
            except Exception as exc:
                log.warning("could not read cluster system_identifier (%s)", exc)
            return DatabaseIdentity(
                system_identifier=sys_id,
                database_oid=int(row[0]) if row[0] is not None else None,
                database_name=str(row[1]),
            )
    except Exception as exc:
        raise RuntimeError(f"failed to inspect database identity: {exc}") from None


def _read_target_identity(target_database_url: str) -> DatabaseIdentity | None:
    try:
        return _read_database_identity(target_database_url)
    except Exception as exc:
        log.warning("could not read database identity (%s)", exc)
        return None


def _assert_target_database_is_empty(target_database_url: str) -> None:
    try:
        with _pg_connect(target_database_url) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT (SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')), (SELECT count(*) FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'), (SELECT count(*) FROM pg_catalog.pg_extension WHERE extname <> 'plpgsql')"
            )
            row = cur.fetchone()
            if row and any((int(c or 0) > 0 for c in row)):
                raise RuntimeError("refusing to restore into non-empty target database")
    except Exception as exc:
        if "refusing to restore into non-empty" in str(exc):
            raise
        raise RuntimeError(
            f"failed to check target database empty state: {exc}"
        ) from None


def _database_is_empty(target_database_url: str) -> bool | None:
    try:
        _assert_target_database_is_empty(target_database_url)
        return True
    except RuntimeError as exc:
        return False if "non-empty" in str(exc) else None


def _validate_blob_members(tar: tarfile.TarFile) -> list[tarfile.TarInfo]:
    validated: list[tarfile.TarInfo] = []
    seen: set[str] = set()
    for member in tar.getmembers():
        name = member.name
        if any((c in name for c in ("\r", "\n", "\x00", "\\"))):
            raise RuntimeError(
                f"unsafe member path in blobs.tar: invalid characters in {name!r}"
            )
        if (
            member.issym()
            or member.islnk()
            or member.isdev()
            or member.ischr()
            or member.isfifo()
        ):
            raise RuntimeError(
                f"unsafe member type in blobs.tar: {member.type} ({name!r})"
            )
        if name.startswith(("/", "\\")):
            raise RuntimeError(f"unsafe absolute path in blobs.tar: {name!r}")
        if ":" in name.split("/")[0]:
            raise RuntimeError(f"unsafe drive specification in blobs.tar: {name!r}")
        parts = [p for p in name.split("/") if p != ""]
        if any((p in ("..", ".") for p in parts)):
            raise RuntimeError(f"path traversal detected in blobs.tar member: {name!r}")
        if member.isdir():
            if not name.startswith("blobs"):
                raise RuntimeError(f"disallowed directory in blobs.tar: {name!r}")
            validated.append(member)
            continue
        if not member.isfile():
            raise RuntimeError(f"only regular files allowed in blobs.tar: {name!r}")
        if not name.startswith("blobs/"):
            raise RuntimeError(
                f"member does not start with blobs/ in blobs.tar: {name!r}"
            )
        rel_path = name[len("blobs/") :].strip("/")
        if not rel_path or "//" in name:
            raise RuntimeError(f"invalid empty or double-slash member path: {name!r}")
        if rel_path in seen:
            raise RuntimeError(f"duplicate member path in blobs.tar: {name!r}")
        seen.add(rel_path)
        validated.append(member)
    return validated


def _resolve_restore_target(target_blobs_dir: str | Path) -> Path:
    raw_path = Path(target_blobs_dir)
    if any((part in ("..", ".") for part in raw_path.parts)):
        raise RuntimeError(
            f"path traversal detected in target blobs dir: {target_blobs_dir}"
        )
    if raw_path.is_symlink():
        raise RuntimeError(f"refusing target blobs dir as symlink: {target_blobs_dir}")
    resolved = raw_path.resolve()
    if resolved.is_symlink():
        raise RuntimeError(f"refusing resolved target blobs dir as symlink: {resolved}")
    if resolved.exists() and (not resolved.is_dir()):
        raise RuntimeError(f"target blobs destination is not a directory: {resolved}")
    return resolved


def _validate_restore_destination(target_blobs_dir: str | Path) -> Path:
    resolved = _resolve_restore_target(target_blobs_dir)
    if resolved.exists():
        try:
            if any(resolved.iterdir()):
                raise RuntimeError(
                    f"refusing to restore into non-empty target blobs dir: {resolved}"
                )
        except PermissionError:
            raise RuntimeError(
                f"permission denied accessing target blobs dir: {resolved}"
            )
    return resolved


def _safe_member_relpath(name: str, *, allowlist: frozenset[str]) -> str | None:
    if (
        not isinstance(name, str)
        or name not in allowlist
        or name.startswith(("/", "\\"))
        or ("\\" in name)
    ):
        return None
    parts = Path(name).parts
    if (
        not parts
        or any((p in ("..", "", ".") for p in parts))
        or Path(*parts).as_posix() != name
    ):
        return None
    return name


def _write_manifest_and_sha(stage: Path, manifest: BackupManifest) -> None:
    man_path = stage / _MANIFEST_FILENAME
    man_path.write_text(
        json.dumps(asdict(manifest), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    _set_private_file(man_path)
    sha_path = stage / _MANIFEST_CHECKSUM_FILENAME
    sha_path.write_text(
        f"{_sha256_file(man_path)}  {_MANIFEST_FILENAME}\n", encoding="utf-8"
    )
    _set_private_file(sha_path)


def _verify_manifest_file_checksum(
    man_path: Path, sha_path: Path, errors: list[str]
) -> None:
    if not sha_path.is_file():
        errors.append(f"{sha_path.name} missing")
        return
    raw = sha_path.read_text(encoding="utf-8").strip()
    if not raw:
        errors.append(f"{sha_path.name} is empty")
        return
    expected = raw.split()[0]
    if len(expected) != 64:
        errors.append(f"{sha_path.name} invalid sha256: {expected!r}")
    elif _sha256_file(man_path) != expected:
        errors.append(
            f"{sha_path.name} mismatch: expected {expected}, got {_sha256_file(man_path)}"
        )


def _pg_dump_to(dest: Path, url: str, *, allow_stub: bool = False) -> str:
    dsn, password = _libpq_dsn_and_password(url)
    pg_dump = shutil.which("pg_dump")
    if pg_dump:
        env = os.environ.copy()
        env.pop("PGPASSFILE", None)
        env["PGCONNECT_TIMEOUT"] = os.environ.get("MAIL_CORE_PG_CONNECT_TIMEOUT", "10")
        if password is not None:
            env["PGPASSWORD"] = password
        else:
            env.pop("PGPASSWORD", None)
        dump_timeout = _timeout_from_env("MAIL_CORE_PG_DUMP_TIMEOUT")
        cmd = [
            pg_dump,
            "--format=custom",
            "--lock-wait-timeout=30000",
            "--file",
            str(dest),
            dsn,
        ]
        try:
            subprocess.run(
                cmd, check=True, capture_output=True, env=env, timeout=dump_timeout
            )
            return "custom"
        except subprocess.TimeoutExpired as exc:
            if not allow_stub:
                raise PgDumpError(f"pg_dump timed out after {dump_timeout}s") from exc
        except subprocess.CalledProcessError as exc:
            detail = (
                exc.stderr.decode(errors="replace")[:500] if exc.stderr else str(exc)
            )
            if not allow_stub:
                raise PgDumpError(f"pg_dump failed: {detail}") from exc
    elif not allow_stub:
        raise PgDumpError("pg_dump binary not found on PATH")
    dest.write_text(
        f"-- mail-core backup stub: pg_dump unavailable or failed\n-- url={_redact_url(url)}\n-- at={datetime.now(timezone.utc).isoformat()}\n",
        encoding="utf-8",
    )
    return _SQL_STUB_METHOD


def _blob_snapshot_filter(tarinfo: tarfile.TarInfo) -> tarfile.TarInfo | None:
    if tarinfo.issym() or tarinfo.islnk():
        return None
    if tarinfo.name == "blobs":
        return tarinfo
    rel = (
        tarinfo.name[len("blobs/") :]
        if tarinfo.name.startswith("blobs/")
        else tarinfo.name
    )
    if any((part.startswith(".") for part in rel.split("/") if part)):
        return None
    if tarinfo.isdir() or (tarinfo.isfile() and tarinfo.name.endswith(".blob")):
        return tarinfo
    return None


def _build_plain_dir(
    out: Path,
    *,
    url: str,
    root: Path,
    include_blobs: bool,
    allow_dump_stub: bool = False,
) -> BackupManifest:
    _make_private_dir(out)
    dump_path = out / "postgres.dump"
    dump_method = _pg_dump_to(dump_path, url, allow_stub=allow_dump_stub)
    _set_private_file(dump_path)
    members: dict[str, dict[str, str | int]] = {
        "postgres.dump": {
            "sha256": _sha256_file(dump_path),
            "size": dump_path.stat().st_size,
            "method": dump_method,
        }
    }
    if include_blobs:
        tar_path = out / "blobs.tar"
        with tarfile.open(tar_path, "w") as tar:
            if root.exists():
                tar.add(root, arcname="blobs", filter=_blob_snapshot_filter)
        _set_private_file(tar_path)
        members["blobs.tar"] = {
            "sha256": _sha256_file(tar_path),
            "size": tar_path.stat().st_size,
        }
    src_ident = None
    try:
        ident = _read_database_identity(url)
        src_ident = {
            "system_identifier": ident.system_identifier,
            "database_oid": ident.database_oid,
            "database_name": ident.database_name,
        }
    except Exception:
        pass
    return BackupManifest(
        created_at=datetime.now(timezone.utc).isoformat(),
        database_url_redacted=_redact_url(url),
        blob_root=_MANIFEST_BLOB_LOGICAL_NAME,
        members=members,
        encrypted=False,
        source_database_identity=src_ident,
    )


def create_backup_package(
    output_dir: str | Path,
    *,
    include_blobs: bool = True,
    database_url_override: str | None = None,
    blobs_dir: Path | None = None,
    encrypt: bool | None = None,
    allow_dump_stub: bool = False,
) -> Path:
    out = Path(output_dir)
    if out.is_symlink():
        raise RuntimeError(f"refusing to use symlink as output directory: {out}")
    url = database_url_override or database_url()
    root = blobs_dir or blob_root()
    do_encrypt = True if encrypt is None else encrypt
    out.parent.mkdir(parents=True, exist_ok=True)
    if not do_encrypt:
        plain_stage = _make_private_dir(
            out.parent / f".staging_plain_{out.name}_{uuid.uuid4().hex}"
        )
        try:
            manifest = _build_plain_dir(
                plain_stage,
                url=url,
                root=root,
                include_blobs=include_blobs,
                allow_dump_stub=allow_dump_stub,
            )
            _write_manifest_and_sha(plain_stage, manifest)
            _atomic_swap_dir(plain_stage, out)
            return out
        finally:
            _safe_rmtree(plain_stage)
    key, version = load_backup_key()
    _ensure_backup_key_separate_from_blobs(key)
    enc_stage = _make_private_dir(
        out.parent / f".staging_enc_{out.name}_{uuid.uuid4().hex}"
    )
    plain_stage = _make_private_dir(enc_stage / f".stage_plain_{uuid.uuid4().hex}")
    tar_tmp = enc_stage / f".archive_{uuid.uuid4().hex}.tar"
    kkbak = enc_stage / "backup.kkbak"
    try:
        manifest = _build_plain_dir(
            plain_stage,
            url=url,
            root=root,
            include_blobs=include_blobs,
            allow_dump_stub=allow_dump_stub,
        )
        _write_manifest_and_sha(plain_stage, manifest)
        with tarfile.open(tar_tmp, mode="w") as tar:
            for path in sorted(plain_stage.rglob("*")):
                if path.is_symlink():
                    raise RuntimeError(f"refusing symlink in backup staging: {path}")
                if path.is_file() and path != tar_tmp:
                    tar.add(path, arcname=str(path.relative_to(plain_stage)))
        _set_private_file(tar_tmp)
        encrypt_file(tar_tmp, kkbak, key=key, key_version=version)
        sealed = BackupManifest(
            created_at=manifest.created_at,
            database_url_redacted=manifest.database_url_redacted,
            blob_root=manifest.blob_root,
            members={
                "backup.kkbak": {
                    "sha256": _sha256_file(kkbak),
                    "size": kkbak.stat().st_size,
                },
                **{f"plain/{k}": v for k, v in manifest.members.items()},
            },
            encrypted=True,
            backup_key_version=version,
            note=manifest.note,
            source_database_identity=manifest.source_database_identity,
        )
        _write_manifest_and_sha(enc_stage, sealed)
        _safe_rmtree(plain_stage)
        _safe_rmtree(tar_tmp)
        _atomic_swap_dir(enc_stage, out)
        return out
    finally:
        _safe_rmtree(plain_stage)
        _safe_rmtree(tar_tmp)
        _safe_rmtree(enc_stage)


def _extract_tar_file(tar_path: Path, extract_dir: Path, errors: list[str]) -> bool:
    try:
        with tarfile.open(tar_path, mode="r") as tar:
            for info in tar.getmembers():
                name = info.name
                if info.issym() or info.islnk():
                    errors.append(f"unsafe symlink or hardlink in tar: {name!r}")
                    return False
                if name.endswith("/"):
                    base = name.rstrip("/")
                    if base and (
                        ".." in Path(base).parts
                        or base.startswith("/")
                        or (
                            not any(
                                (
                                    a == base or a.startswith(base + "/")
                                    for a in _INNER_TAR_ALLOWLIST
                                )
                            )
                        )
                    ):
                        errors.append(f"unsafe tar member: {name!r}")
                        return False
                    continue
                if (
                    name not in _INNER_TAR_ALLOWLIST
                    or ".." in Path(name).parts
                    or name.startswith("/")
                ):
                    errors.append(f"unsafe or unexpected tar member: {name!r}")
                    return False
            tar.extractall(extract_dir, filter="data")
            for p in extract_dir.rglob("*"):
                if p.is_symlink():
                    errors.append(f"unexpected symlink after extract: {p.name!r}")
                    return False
                if p.is_file():
                    _set_private_file(p)
                elif p.is_dir():
                    try:
                        p.chmod(448)
                    except OSError:
                        pass
    except tarfile.TarError as exc:
        errors.append(f"inner tar extract failed: {exc}")
        return False
    return True


def _verify_plain_tree(
    work: Path,
    *,
    checked: int,
    errors: list[str],
    key_version: int | None,
    allow_stub: bool,
) -> RestoreVerifyResult:
    man_path = work / _MANIFEST_FILENAME
    if not man_path.is_file():
        return RestoreVerifyResult(
            ok=False,
            members_checked=checked,
            errors=errors + [f"{_MANIFEST_FILENAME} missing"],
            backup_key_version=key_version,
        )
    try:
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return RestoreVerifyResult(
            ok=False,
            members_checked=checked,
            errors=errors + [f"{_MANIFEST_FILENAME} invalid: {exc}"],
            backup_key_version=key_version,
        )
    if not isinstance(manifest, dict):
        return RestoreVerifyResult(
            ok=False,
            members_checked=checked,
            errors=errors + [f"{_MANIFEST_FILENAME} is not an object"],
            backup_key_version=key_version,
        )
    _verify_manifest_file_checksum(man_path, work / _MANIFEST_CHECKSUM_FILENAME, errors)
    members = manifest.get("members") or {}
    if not isinstance(members, dict):
        return RestoreVerifyResult(
            ok=False,
            members_checked=checked,
            errors=errors + ["manifest members must be an object"],
            backup_key_version=key_version,
        )
    if "postgres.dump" not in members:
        errors.append("required member postgres.dump missing from manifest")
    work_res = work.resolve(strict=False)
    for name, meta in members.items():
        if isinstance(name, str) and (
            name.startswith("plain/") or name == "backup.kkbak"
        ):
            continue
        if (
            not isinstance(name, str)
            or _safe_member_relpath(name, allowlist=_PLAIN_MEMBER_ALLOWLIST) is None
        ):
            errors.append(f"disallowed member name: {name!r}")
            continue
        if not isinstance(meta, dict):
            errors.append(f"invalid member metadata for {name}: expected object")
            continue
        cand = work.joinpath(*Path(name).parts)
        if (
            cand.is_symlink()
            or not cand.is_file()
            or work_res not in cand.resolve(strict=False).parents
        ):
            errors.append(f"missing member {name}")
            continue
        if meta.get("method") == _SQL_STUB_METHOD and (not allow_stub):
            errors.append(
                f"{name} is {_SQL_STUB_METHOD} (pg_dump failed or skipped); backup is not restoreable"
            )
        expected = str(meta.get("sha256") or "")
        actual = _sha256_file(cand)
        if len(expected) != 64:
            errors.append(f"invalid or missing sha256 for {name}")
        elif actual != expected:
            errors.append(
                f"checksum mismatch for {name}: expected {expected}, got {actual}"
            )
        checked += 1
    return RestoreVerifyResult(
        ok=not errors,
        members_checked=checked,
        errors=errors,
        backup_key_version=key_version,
    )


def verify_backup_package(
    package_dir: str | Path,
    *,
    env: dict[str, str] | None = None,
    allow_stub: bool = False,
) -> RestoreVerifyResult:
    root = Path(package_dir)
    errors: list[str] = []
    key_version: int | None = None
    checked = 0
    kkbak = root / "backup.kkbak"
    outer_man = root / _MANIFEST_FILENAME
    is_sealed = kkbak.is_file()
    if outer_man.is_file():
        try:
            is_sealed = bool(
                json.loads(outer_man.read_text(encoding="utf-8")).get("encrypted")
            )
        except Exception:
            is_sealed = kkbak.is_file()
    if is_sealed and kkbak.is_file():
        if not outer_man.is_file():
            return RestoreVerifyResult(
                ok=False,
                members_checked=0,
                errors=[f"outer {_MANIFEST_FILENAME} missing"],
            )
        _verify_manifest_file_checksum(
            outer_man, root / _MANIFEST_CHECKSUM_FILENAME, errors
        )
        try:
            outer = json.loads(outer_man.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return RestoreVerifyResult(
                ok=False,
                members_checked=0,
                errors=[f"outer {_MANIFEST_FILENAME} invalid: {exc}"],
            )
        if not isinstance(outer, dict) or not isinstance(
            outer.get("members") or {}, dict
        ):
            return RestoreVerifyResult(
                ok=False, members_checked=0, errors=errors + ["outer manifest invalid"]
            )
        outer_members = outer.get("members") or {}
        meta = outer_members.get("backup.kkbak") or {}
        if not isinstance(meta, dict):
            return RestoreVerifyResult(
                ok=False,
                members_checked=0,
                errors=errors
                + ["outer manifest backup.kkbak metadata must be an object"],
            )
        expected_kk = str(meta.get("sha256") or "")
        if not expected_kk:
            errors.append("outer manifest missing backup.kkbak sha256")
        elif _sha256_file(kkbak) != expected_kk:
            errors.append(
                f"checksum mismatch for backup.kkbak: expected {expected_kk}, got {_sha256_file(kkbak)}"
            )
            return RestoreVerifyResult(ok=False, members_checked=checked, errors=errors)
        else:
            checked += 1
        for name in outer_members:
            if _safe_member_relpath(name, allowlist=_OUTER_MEMBER_ALLOWLIST) is None:
                errors.append(f"disallowed outer member name: {name!r}")
        extract_dir = root / f".verify_{uuid.uuid4().hex}"
        if extract_dir.is_symlink():
            return RestoreVerifyResult(
                ok=False,
                members_checked=checked,
                errors=errors + [f"refusing symlink: {extract_dir}"],
            )
        _make_private_dir(extract_dir)
        decrypted_tar = extract_dir / f".decrypted_{uuid.uuid4().hex}.tar"
        try:
            try:
                key_version = decrypt_file(
                    kkbak, decrypted_tar, keyring=load_backup_keyring(env)
                )
            except Exception as exc:
                return RestoreVerifyResult(
                    ok=False,
                    members_checked=checked,
                    errors=errors + [f"decrypt failed: {exc}"],
                )
            if not _extract_tar_file(decrypted_tar, extract_dir, errors):
                return RestoreVerifyResult(
                    ok=False,
                    members_checked=checked,
                    errors=errors,
                    backup_key_version=key_version,
                )
            decrypted_tar.unlink(missing_ok=True)
            return _verify_plain_tree(
                extract_dir,
                checked=checked,
                errors=errors,
                key_version=key_version,
                allow_stub=allow_stub,
            )
        finally:
            _safe_rmtree(extract_dir)
    return _verify_plain_tree(
        root,
        checked=checked,
        errors=errors,
        key_version=key_version,
        allow_stub=allow_stub,
    )


def run_backup(*, output_dir: str | None = None, encrypt: bool | None = None) -> dict:
    dest = Path(
        output_dir
        or os.environ.get("MAIL_CORE_BACKUP_DIR")
        or "[REDACTED]mail-core-backup"
    )
    if dest.is_symlink():
        raise RuntimeError(f"refusing backup destination as symlink: {dest}")
    do_encrypt = True if encrypt is None else encrypt
    if do_encrypt:
        load_backup_key()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _backup_destination_lock(dest):
        staging_dir = _make_private_dir(
            dest.parent / f".staging_{dest.name}_{uuid.uuid4().hex}"
        )
        try:
            path = create_backup_package(staging_dir, encrypt=do_encrypt)
            verify = verify_backup_package(path)
            if not verify.ok:
                _safe_rmtree(staging_dir)
                return {
                    "status": "verify_failed",
                    "path": str(dest),
                    "files": [],
                    "verify": {
                        "ok": False,
                        "members_checked": verify.members_checked,
                        "errors": verify.errors,
                        "backup_key_version": verify.backup_key_version,
                    },
                }
            _atomic_swap_dir(staging_dir, dest)
            try:
                from mail_core.db.session import get_session_factory
                from mail_core.mail.storage.models import AppSetting

                with get_session_factory()() as session:
                    val = json.dumps(
                        {
                            "finished_at": datetime.now(timezone.utc).isoformat(),
                            "status": "ok",
                        },
                        sort_keys=True,
                    )
                    row = session.get(AppSetting, "backup:last_success")
                    if row is None:
                        session.add(AppSetting(key="backup:last_success", value=val))
                    else:
                        row.value = val
                    session.commit()
            except Exception as exc:
                log.warning("failed to record backup:last_success: %s", exc)
            return {
                "status": "ok",
                "path": str(dest),
                "files": sorted(
                    (p.name for p in dest.iterdir() if not p.name.startswith("."))
                ),
                "verify": {
                    "ok": True,
                    "members_checked": verify.members_checked,
                    "errors": verify.errors,
                    "backup_key_version": verify.backup_key_version,
                },
            }
        finally:
            _safe_rmtree(staging_dir)


def _validate_operation_id(operation_id: str) -> str:
    if (
        not operation_id
        or len(operation_id) > 64
        or any((not (c.isalnum() or c in "-_") for c in operation_id))
    ):
        raise RuntimeError(f"invalid restore operation_id: {operation_id!r}")
    return operation_id


def _operation_log_payload(
    *,
    operation_id: str,
    package_digest: str,
    target_blobs: Path,
    target_database_url: str,
    target_ident: DatabaseIdentity | None,
    stage: str,
) -> dict:
    scheme, host, port, database_name = _restore_database_identity(target_database_url)
    return {
        "operation_id": operation_id,
        "package_digest": package_digest,
        "target_paths": {"blobs_dir": str(target_blobs)},
        "database_identity": {
            "scheme": scheme,
            "host": host,
            "port": port,
            "database_name": database_name,
            "system_identifier": target_ident.system_identifier
            if target_ident
            else None,
            "database_oid": target_ident.database_oid if target_ident else None,
        },
        "stage": stage,
    }


def _write_restore_operation_log(
    target_blobs: Path, payload: dict, *, stage: str
) -> dict:
    data = {key: payload[key] for key in _RESTORE_OPERATION_LOG_KEYS}
    data["stage"] = stage
    tmp = target_blobs / f"{_RESTORE_OPERATION_LOG_FILENAME}.tmp-{uuid.uuid4().hex}"
    with tmp.open("xb") as fh:
        fh.write((json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())
    _set_private_file(tmp)
    tmp.replace(target_blobs / _RESTORE_OPERATION_LOG_FILENAME)
    _fsync_dir(target_blobs)
    return data


def _read_restore_operation_log(target_blobs: Path) -> dict | None:
    path = target_blobs / _RESTORE_OPERATION_LOG_FILENAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"restore operation log is corrupt: {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("operation_id"), str):
        raise RuntimeError(f"restore operation log is corrupt: {path}")
    return data


def _assert_operation_log_matches(
    op_log: dict,
    *,
    operation_id: str,
    target_blobs: Path,
    target_database_url: str | None = None,
    target_ident: DatabaseIdentity | None = None,
) -> None:
    if op_log.get("operation_id") != operation_id:
        raise RuntimeError(
            f"restore operation id mismatch: target belongs to operation {op_log.get('operation_id')!r}, not {operation_id!r}"
        )
    if (op_log.get("target_paths") or {}).get("blobs_dir") != str(target_blobs):
        raise RuntimeError("restore operation target path mismatch")
    if target_database_url is None:
        return
    scheme, host, port, database_name = _restore_database_identity(target_database_url)
    identity = op_log.get("database_identity") or {}
    for key, current in (
        ("scheme", scheme),
        ("host", host),
        ("port", port),
        ("database_name", database_name),
    ):
        if identity.get(key) is not None and identity.get(key) != current:
            raise RuntimeError(
                f"restore operation database identity mismatch: {key} is {identity.get(key)!r} in the operation log, not {current!r}"
            )
    if target_ident is not None:
        for key, current in (
            ("system_identifier", target_ident.system_identifier),
            ("database_oid", target_ident.database_oid),
        ):
            logged = identity.get(key)
            if logged is not None and current is None:
                raise RuntimeError(
                    f"restore operation database identity mismatch: cluster {key} is {logged!r} in the operation log, but current is unknown"
                )
            if logged is not None and current is not None and (logged != current):
                raise RuntimeError(
                    f"restore operation database identity mismatch: cluster {key} is {logged!r} in the operation log, not {current!r}"
                )


@dataclass(frozen=True, slots=True)
class _PreparedRestorePackage:
    manifest: dict
    package_size: int
    package_digest: str
    dump_file: Path
    blobs_tar: Path | None


def _prepare_restore_package(
    pkg_dir: Path,
    work_dir: Path,
    *,
    keyring: dict[int, bytes] | None,
    allow_stub: bool,
    source_ident: DatabaseIdentity | None,
    target_ident: DatabaseIdentity | None,
    check_source_cluster: bool = True,
) -> _PreparedRestorePackage:
    snapshot_dir = _make_private_dir(work_dir / "package")
    for name in (
        "backup.kkbak",
        _MANIFEST_FILENAME,
        _MANIFEST_CHECKSUM_FILENAME,
        *_PLAIN_MEMBER_ALLOWLIST,
    ):
        src = pkg_dir / name
        if src.is_symlink():
            raise RuntimeError(f"refusing symlink in restore package: {name}")
        if src.is_file():
            shutil.copyfile(src, snapshot_dir / name)
            _set_private_file(snapshot_dir / name)
    pkg_size = sum((f.stat().st_size for f in snapshot_dir.glob("**/*") if f.is_file()))
    vr = verify_backup_package(snapshot_dir, allow_stub=allow_stub)
    if not vr.ok:
        raise RuntimeError(f"backup package verification failed: {vr.errors}")
    h = hashlib.sha256()
    for p in sorted(
        (x for x in snapshot_dir.iterdir() if x.is_file()), key=lambda x: x.name
    ):
        h.update(
            p.name.encode("utf-8") + b"\x00" + _sha256_file(p).encode("ascii") + b"\n"
        )
    package_digest = h.hexdigest()
    kkbak = snapshot_dir / "backup.kkbak"
    if kkbak.is_file():
        plain_tar = work_dir / "plain.tar"
        decrypt_file(kkbak, plain_tar, keyring=keyring or load_backup_keyring())
        extract_dir = _make_private_dir(work_dir / "extracted")
        errors: list[str] = []
        if not _extract_tar_file(plain_tar, extract_dir, errors):
            raise RuntimeError(f"tar extraction failed: {errors}")
    else:
        extract_dir = snapshot_dir
    man_path = extract_dir / _MANIFEST_FILENAME
    if not man_path.is_file():
        raise RuntimeError(f"missing {_MANIFEST_FILENAME} in backup archive")
    manifest = json.loads(man_path.read_text(encoding="utf-8"))
    if check_source_cluster:
        eff_src = source_ident
        man_src = manifest.get("source_database_identity")
        if eff_src is None and isinstance(man_src, dict):
            eff_src = DatabaseIdentity(
                man_src.get("system_identifier"),
                man_src.get("database_oid"),
                man_src.get("database_name", ""),
            )
        if (
            eff_src is not None
            and target_ident is not None
            and (eff_src.system_identifier is not None)
            and (eff_src.system_identifier == target_ident.system_identifier)
            and (
                eff_src.database_oid is not None
                and eff_src.database_oid == target_ident.database_oid
                or eff_src.database_name == target_ident.database_name
            )
        ):
            raise RuntimeError("refusing to restore onto source database")
    if manifest.get("members", {}).get("postgres.dump", {}).get(
        "method", "custom"
    ) == _SQL_STUB_METHOD and (not allow_stub):
        raise RuntimeError("refusing to restore stub backup without allow_stub")
    blobs_tar = extract_dir / "blobs.tar"
    return _PreparedRestorePackage(
        manifest,
        pkg_size,
        package_digest,
        extract_dir / "postgres.dump",
        blobs_tar if blobs_tar.is_file() else None,
    )


def _blob_tar_inventory(blobs_tar: Path) -> tuple[dict[str, str], list[str]]:
    inventory: dict[str, str] = {}
    dirs: list[str] = []
    with tarfile.open(blobs_tar, "r") as t:
        for member in _validate_blob_members(t):
            rel = (
                member.name[len("blobs/") :].strip("/")
                if member.name.startswith("blobs/")
                else ""
            )
            if member.isdir():
                if rel:
                    dirs.append(rel)
                continue
            f = t.extractfile(member)
            if f is None:
                raise RuntimeError(f"cannot read blobs.tar member: {member.name!r}")
            h = hashlib.sha256()
            with f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            inventory[rel] = h.hexdigest()
    return (inventory, dirs)


def _extract_blobs_to_staging(
    blobs_tar: Path, staging_blobs: Path
) -> tuple[dict[str, str], list[str]]:
    inventory: dict[str, str] = {}
    dirs: list[str] = []
    with tarfile.open(blobs_tar, "r") as t:
        for member in _validate_blob_members(t):
            rel = (
                member.name[len("blobs/") :].strip("/")
                if member.name.startswith("blobs/")
                else ""
            )
            if member.isdir():
                if rel:
                    dirs.append(rel)
                    make_private_chain(staging_blobs / rel, staging_blobs, strict=True)
                continue
            dest_file = staging_blobs / rel
            make_private_chain(dest_file.parent, staging_blobs, strict=True)
            f = t.extractfile(member)
            if f is None:
                raise RuntimeError(f"cannot read blobs.tar member: {member.name!r}")
            temp_file = dest_file.with_name(
                f".{dest_file.name}.restore-{uuid.uuid4().hex}"
            )
            streamed = hashlib.sha256()
            created = False
            try:
                fd = os.open(temp_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 384)
                created = True
                try:
                    os.fchmod(fd, 384)
                except (AttributeError, OSError):
                    pass
                with f, os.fdopen(fd, "wb") as out:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        streamed.update(chunk)
                        out.write(chunk)
                    out.flush()
                    os.fsync(out.fileno())
                temp_file.replace(dest_file)
            finally:
                if created:
                    temp_file.unlink(missing_ok=True)
            if _sha256_file(dest_file) != streamed.hexdigest():
                raise RuntimeError(f"extracted blob checksum mismatch for {rel}")
            inventory[rel] = streamed.hexdigest()
    return (inventory, dirs)


def _publish_rename(src: Path, dst: Path, root: Path) -> None:
    if (
        root not in src.resolve().parents
        or root not in dst.resolve(strict=False).parents
    ):
        raise RuntimeError(
            f"refusing publish rename outside target root: {src} -> {dst}"
        )
    src.replace(dst)


def _publish_staged_blobs(
    staging_blobs: Path, target_blobs: Path, inventory: dict[str, str], dirs: list[str]
) -> int:
    for rel_dir in dirs:
        make_private_chain(target_blobs / rel_dir, target_blobs, strict=True)
    for rel_path, expected in sorted(inventory.items()):
        dest_file = target_blobs / rel_path
        staged_file = staging_blobs / rel_path
        if dest_file.is_file():
            if _sha256_file(dest_file) != expected:
                raise RuntimeError(
                    f"refusing to overwrite existing blob with a different checksum: {rel_path}"
                )
            staged_file.unlink(missing_ok=True)
            continue
        if dest_file.exists():
            raise RuntimeError(f"refusing to overwrite existing blob path: {rel_path}")
        if not staged_file.is_file():
            raise RuntimeError(f"staged blob missing before publish: {rel_path}")
        make_private_chain(dest_file.parent, target_blobs, strict=True)
        _publish_rename(staged_file, dest_file, target_blobs)
        _fsync_dir(dest_file.parent)
    _safe_rmtree(staging_blobs)
    _fsync_dir(target_blobs)
    return len(inventory)


def _target_blob_files(target_blobs: Path) -> dict[str, Path]:
    found: dict[str, Path] = {}
    if not target_blobs.is_dir():
        return found
    for path in target_blobs.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(target_blobs).as_posix()
        first = rel.split("/", 1)[0]
        if (
            first == _RESTORE_OPERATION_LOG_FILENAME
            or first.startswith(_RESTORE_OPERATION_LOG_FILENAME + ".tmp-")
            or first.startswith(_RESTORE_STAGING_PREFIX)
        ):
            continue
        found[rel] = path
    return found


def _verify_published_blob_files(target_blobs: Path, inventory: dict[str, str]) -> None:
    actual = _target_blob_files(target_blobs)
    if set(actual) != set(inventory):
        raise RuntimeError(
            f"published blob file set mismatch with the backup package: missing={sorted(set(inventory) - set(actual))}, unexpected={sorted(set(actual) - set(inventory))}"
        )
    for rel_path, path in actual.items():
        if _sha256_file(path) != inventory[rel_path]:
            raise RuntimeError(f"published blob checksum mismatch: {rel_path}")


def _verify_published_blob_subset(
    target_blobs: Path, inventory: dict[str, str]
) -> None:
    for rel_path, path in _target_blob_files(target_blobs).items():
        if rel_path not in inventory:
            raise RuntimeError(
                f"unexpected file in restore target, not from this backup: {rel_path}"
            )
        if _sha256_file(path) != inventory[rel_path]:
            raise RuntimeError(f"published blob checksum mismatch: {rel_path}")


def _verify_restored_state(
    target_database_url: str,
    target_blobs: Path,
    inventory: dict[str, str],
    *,
    db_reachable: bool,
) -> None:
    _verify_published_blob_files(target_blobs, inventory)
    if not db_reachable:
        return
    try:
        with _pg_connect(target_database_url) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog', 'information_schema')"
            )
            tables = {str(r[0]) for r in cur.fetchall()}
            missing = sorted(_RESTORE_REQUIRED_TABLES - tables)
            if missing:
                raise RuntimeError(
                    f"restored database schema verification failed: missing tables {missing}"
                )
            for label, q in (
                (
                    "messages.raw_blob_id without message_blobs",
                    "SELECT count(*) FROM messages m LEFT JOIN message_blobs b ON b.id = m.raw_blob_id WHERE m.raw_blob_id IS NOT NULL AND b.id IS NULL",
                ),
                (
                    "attachments without message_blobs",
                    "SELECT count(*) FROM attachments a LEFT JOIN message_blobs b ON b.id = a.blob_id WHERE a.blob_id IS NOT NULL AND b.id IS NULL",
                ),
                (
                    "message_bodies without messages",
                    "SELECT count(*) FROM message_bodies mb LEFT JOIN messages m ON m.id = mb.message_id WHERE m.id IS NULL",
                ),
            ):
                cur.execute(q)
                row = cur.fetchone()
                if row and row[0] > 0:
                    raise RuntimeError(
                        f"restored database business association verification failed: {row[0]} rows of {label}"
                    )
            cur.execute(
                "SELECT storage_path FROM message_blobs WHERE storage_path IS NOT NULL LIMIT 50"
            )
            storage_paths = [str(r[0]) for r in cur.fetchall()]
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"restored database verification failed: {exc}") from exc
    root_res = target_blobs.resolve()
    samples: list[Path] = []
    for sp in storage_paths:
        cand = (root_res / sp).resolve()
        if root_res not in cand.parents:
            raise RuntimeError(
                f"restored database verification failed: storage_path escapes the target blob root: {sp!r}"
            )
        if not cand.is_file():
            raise RuntimeError(
                f"restored blob referenced by the database is missing: {sp}"
            )
        with cand.open("rb") as fh:
            if fh.read(len(_BLOB_MAGIC)) == _BLOB_MAGIC and len(samples) < 3:
                samples.append(cand)
    if samples:
        try:
            keyring = load_keyring_from_env()
        except BlobCryptoError as exc:
            raise RuntimeError(
                f"blob decryption sample verification failed: {exc}"
            ) from exc
        for p in samples:
            try:
                with p.open("rb") as fh:
                    pt = b"".join(iter_unwrap(fh, keyring=keyring))
            except BlobCryptoError as exc:
                raise RuntimeError(
                    f"blob decryption sample verification failed for {p.relative_to(root_res)}: {exc}"
                ) from exc
            stem = p.name.removesuffix(".blob")
            if (
                len(stem) == 64
                and all((c in "0123456789abcdef" for c in stem))
                and (hashlib.sha256(pt).hexdigest() != stem)
            ):
                raise RuntimeError(
                    f"blob decryption sample verification failed: plaintext digest mismatch for {p.relative_to(root_res)}"
                )


def _run_pg_restore(dump_file: Path, target_database_url: str) -> None:
    if not dump_file.is_file():
        raise RuntimeError("missing postgres.dump in backup archive")
    dsn, password = _libpq_dsn_and_password(target_database_url)
    pg_restore = shutil.which("pg_restore")
    if not pg_restore:
        raise RuntimeError("pg_restore executable not found on PATH")
    env = os.environ.copy()
    env.pop("PGPASSFILE", None)
    env["PGCONNECT_TIMEOUT"] = os.environ.get("MAIL_CORE_PG_CONNECT_TIMEOUT", "10")
    if password is not None:
        env["PGPASSWORD"] = password
    else:
        env.pop("PGPASSWORD", None)
    restore_timeout = _timeout_from_env("MAIL_CORE_PG_RESTORE_TIMEOUT")
    cmd = [
        pg_restore,
        "--exit-on-error",
        "--single-transaction",
        "--no-owner",
        "--no-privileges",
        "--dbname",
        dsn,
        str(dump_file),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, env=env, timeout=restore_timeout)
    except subprocess.TimeoutExpired as exc:
        raise RestoreCommitUncertainError(
            f"pg_restore timed out after {restore_timeout}s; its commit outcome is unknown"
        ) from exc
    if res.returncode != 0:
        err_msg = (res.stderr or b"").decode("utf-8", errors="replace").strip()[
            :1000
        ] or "(no stderr output)"
        raise RuntimeError(f"pg_restore failed ({res.returncode}): {err_msg}")


def _execute_db_step(
    *,
    target_blobs: Path,
    log_payload: dict,
    dump_file: Path,
    target_database_url: str,
    target_ident: DatabaseIdentity | None,
    begun: datetime,
    package_size: int,
    blobs_restored: int,
    inventory: dict[str, str],
) -> RestoreResult:
    op_id = log_payload["operation_id"]
    try:
        _run_pg_restore(dump_file, target_database_url)
    except RestoreCommitUncertainError as exc:
        _write_restore_operation_log(
            target_blobs, log_payload, stage="needs_verification"
        )
        raise RuntimeError(
            f"restore operation {op_id} entered needs_verification: {exc}"
        ) from exc
    except RuntimeError:
        _write_restore_operation_log(target_blobs, log_payload, stage="db_failed")
        raise
    try:
        _verify_restored_state(
            target_database_url,
            target_blobs,
            inventory,
            db_reachable=target_ident is not None,
        )
    except Exception as exc:
        _write_restore_operation_log(
            target_blobs, log_payload, stage="needs_verification"
        )
        raise RuntimeError(
            f"restore operation {op_id} entered needs_verification: post-restore verification did not complete: {exc}"
        ) from exc
    _write_restore_operation_log(target_blobs, log_payload, stage="complete")
    return RestoreResult(
        ok=True,
        database_restored=True,
        blobs_restored=blobs_restored,
        duration_seconds=(datetime.now(timezone.utc) - begun).total_seconds(),
        package_size_bytes=package_size,
        errors=[],
        operation_id=op_id,
        stage="complete",
    )


def _resolve_package_dir(package_path: str | Path) -> Path:
    pkg = Path(package_path).resolve()
    if pkg.is_dir():
        return pkg
    if pkg.is_file():
        return pkg.parent
    raise FileNotFoundError(f"backup package not found: {pkg}")


def restore_backup_package(
    package_path: str | Path,
    *,
    target_database_url: str,
    target_blobs_dir: str | Path,
    keyring: dict[int, bytes] | None = None,
    allow_stub: bool = False,
    source_database_url: str,
    operation_id: str | None = None,
) -> RestoreResult:
    begun = datetime.now(timezone.utc)
    pkg_dir = _resolve_package_dir(package_path)
    if _restore_database_identity(source_database_url) == _restore_database_identity(
        target_database_url
    ):
        raise RuntimeError("refusing to restore onto source database")
    target_ident = _read_target_identity(target_database_url)
    source_ident = _read_target_identity(source_database_url)
    if (
        source_ident is not None
        and target_ident is not None
        and (source_ident.system_identifier is not None)
        and (source_ident.system_identifier == target_ident.system_identifier)
        and (
            source_ident.database_oid is not None
            and source_ident.database_oid == target_ident.database_oid
            or source_ident.database_name == target_ident.database_name
        )
    ):
        raise RuntimeError("refusing to restore onto source database")
    if target_ident is not None:
        _assert_target_database_is_empty(target_database_url)
    target_blobs = _resolve_restore_target(target_blobs_dir)
    if target_blobs.is_dir():
        existing_log = _read_restore_operation_log(target_blobs)
        if existing_log is not None:
            existing_stage = str(existing_log.get("stage") or "")
            if existing_stage == "blobs_published":
                _write_restore_operation_log(
                    target_blobs, existing_log, stage="needs_verification"
                )
                existing_stage = "needs_verification"
            raise RuntimeError(
                f"refusing fresh restore: target already belongs to restore operation {existing_log.get('operation_id')} (stage {existing_stage})"
            )
    target_blobs = _validate_restore_destination(target_blobs_dir)
    op_id = _validate_operation_id(operation_id or uuid.uuid4().hex)
    target_blobs.parent.mkdir(parents=True, exist_ok=True)
    _make_private_dir(target_blobs, strict=True)
    with _backup_destination_lock(target_blobs):
        if _read_restore_operation_log(target_blobs) is not None:
            raise RuntimeError(
                "refusing fresh restore: a restore operation log appeared in the target while acquiring the exclusive lock"
            )
        work_dir = _make_private_dir(
            pkg_dir.parent / f".restore_work_{uuid.uuid4().hex}"
        )
        try:
            prepared = _prepare_restore_package(
                pkg_dir,
                work_dir,
                keyring=keyring,
                allow_stub=allow_stub,
                source_ident=source_ident,
                target_ident=target_ident,
            )
            log_payload = _operation_log_payload(
                operation_id=op_id,
                package_digest=prepared.package_digest,
                target_blobs=target_blobs,
                target_database_url=target_database_url,
                target_ident=target_ident,
                stage="staging",
            )
            _write_restore_operation_log(target_blobs, log_payload, stage="staging")
            inventory: dict[str, str] = {}
            if prepared.blobs_tar is not None:
                staging_blobs = _make_private_dir(
                    target_blobs / f"{_RESTORE_STAGING_PREFIX}{op_id}"
                )
                inventory, dirs = _extract_blobs_to_staging(
                    prepared.blobs_tar, staging_blobs
                )
                _publish_staged_blobs(staging_blobs, target_blobs, inventory, dirs)
            _write_restore_operation_log(
                target_blobs, log_payload, stage="blobs_published"
            )
            return _execute_db_step(
                target_blobs=target_blobs,
                log_payload=log_payload,
                dump_file=prepared.dump_file,
                target_database_url=target_database_url,
                target_ident=target_ident,
                begun=begun,
                package_size=prepared.package_size,
                blobs_restored=len(inventory),
                inventory=inventory,
            )
        finally:
            _safe_rmtree(work_dir)


def resume_restore_backup_package(
    package_path: str | Path,
    *,
    operation_id: str,
    target_database_url: str,
    target_blobs_dir: str | Path,
    keyring: dict[int, bytes] | None = None,
    allow_stub: bool = False,
    source_database_url: str,
) -> RestoreResult:
    begun = datetime.now(timezone.utc)
    pkg_dir = _resolve_package_dir(package_path)
    if _restore_database_identity(source_database_url) == _restore_database_identity(
        target_database_url
    ):
        raise RuntimeError("refusing to restore onto source database")
    op_id = _validate_operation_id(operation_id)
    target_blobs = _resolve_restore_target(target_blobs_dir)
    if not target_blobs.is_dir():
        raise RuntimeError(
            f"restore resume refused: target blobs dir does not exist: {target_blobs}"
        )
    _make_private_dir(target_blobs, strict=True)
    target_ident = _read_target_identity(target_database_url)
    source_ident = _read_target_identity(source_database_url)

    def _load_and_check_log() -> tuple[dict, str]:
        op_log = _read_restore_operation_log(target_blobs)
        if op_log is None:
            raise RuntimeError(
                f"restore resume refused: no restore operation log in target: {target_blobs}"
            )
        _assert_operation_log_matches(
            op_log,
            operation_id=op_id,
            target_blobs=target_blobs,
            target_database_url=target_database_url,
            target_ident=target_ident,
        )
        st = str(op_log.get("stage") or "")
        if st == "needs_verification":
            raise RuntimeError(
                f"restore operation {op_id} is in needs_verification; explicit verification is required before any replay"
            )
        return (op_log, st)

    _load_and_check_log()
    with _backup_destination_lock(target_blobs):
        op_log, stage = _load_and_check_log()
        work_dir = _make_private_dir(
            pkg_dir.parent / f".restore_work_{uuid.uuid4().hex}"
        )
        try:
            prepared = _prepare_restore_package(
                pkg_dir,
                work_dir,
                keyring=keyring,
                allow_stub=allow_stub,
                source_ident=source_ident,
                target_ident=target_ident,
                check_source_cluster=False,
            )
            if prepared.package_digest != op_log.get("package_digest"):
                raise RuntimeError(
                    "restore resume refused: package digest mismatch with the restore operation log"
                )
            inventory, dirs = (
                _blob_tar_inventory(prepared.blobs_tar)
                if prepared.blobs_tar is not None
                else ({}, [])
            )
            log_payload = _operation_log_payload(
                operation_id=op_id,
                package_digest=prepared.package_digest,
                target_blobs=target_blobs,
                target_database_url=target_database_url,
                target_ident=target_ident,
                stage=stage,
            )
            if stage == "complete":
                _verify_published_blob_files(target_blobs, inventory)
                return RestoreResult(
                    ok=True,
                    database_restored=True,
                    blobs_restored=len(inventory),
                    duration_seconds=(
                        datetime.now(timezone.utc) - begun
                    ).total_seconds(),
                    package_size_bytes=prepared.package_size,
                    errors=[],
                    operation_id=op_id,
                    stage="complete",
                )
            if stage == "staging":
                _verify_published_blob_subset(target_blobs, inventory)
                _write_restore_operation_log(target_blobs, log_payload, stage="staging")
                staging_blobs = target_blobs / f"{_RESTORE_STAGING_PREFIX}{op_id}"
                _safe_rmtree(staging_blobs)
                if prepared.blobs_tar is not None:
                    _make_private_dir(staging_blobs)
                    inventory, dirs = _extract_blobs_to_staging(
                        prepared.blobs_tar, staging_blobs
                    )
                    _publish_staged_blobs(staging_blobs, target_blobs, inventory, dirs)
                _write_restore_operation_log(
                    target_blobs, log_payload, stage="blobs_published"
                )
            elif stage in ("blobs_published", "db_failed"):
                _verify_published_blob_files(target_blobs, inventory)
                if target_ident is not None:
                    empty = _database_is_empty(target_database_url)
                    if empty is not True:
                        _write_restore_operation_log(
                            target_blobs, log_payload, stage="needs_verification"
                        )
                        reason = (
                            "target database is not empty"
                            if empty is False
                            else "target database empty state could not be determined"
                        )
                        raise RuntimeError(
                            f"restore operation {op_id} entered needs_verification: {reason}"
                        )
            else:
                raise RuntimeError(
                    f"restore resume refused: unknown operation stage {stage!r}"
                )
            return _execute_db_step(
                target_blobs=target_blobs,
                log_payload=log_payload,
                dump_file=prepared.dump_file,
                target_database_url=target_database_url,
                target_ident=target_ident,
                begun=begun,
                package_size=prepared.package_size,
                blobs_restored=len(inventory),
                inventory=inventory,
            )
        finally:
            _safe_rmtree(work_dir)


def verify_restore_operation(
    package_path: str | Path,
    *,
    operation_id: str,
    target_database_url: str,
    target_blobs_dir: str | Path,
    keyring: dict[int, bytes] | None = None,
    allow_stub: bool = False,
    source_database_url: str,
) -> RestoreResult:
    begun = datetime.now(timezone.utc)
    pkg_dir = _resolve_package_dir(package_path)
    if _restore_database_identity(source_database_url) == _restore_database_identity(
        target_database_url
    ):
        raise RuntimeError("refusing to restore onto source database")
    op_id = _validate_operation_id(operation_id)
    target_blobs = _resolve_restore_target(target_blobs_dir)
    target_ident = _read_target_identity(target_database_url)
    source_ident = _read_target_identity(source_database_url)

    def _load_and_check() -> tuple[dict, str]:
        op_log = (
            _read_restore_operation_log(target_blobs) if target_blobs.is_dir() else None
        )
        if op_log is None:
            raise RuntimeError(
                f"restore verification refused: no restore operation log in target: {target_blobs}"
            )
        _assert_operation_log_matches(
            op_log,
            operation_id=op_id,
            target_blobs=target_blobs,
            target_database_url=target_database_url,
            target_ident=target_ident,
        )
        st = str(op_log.get("stage") or "")
        if st not in ("complete", "needs_verification"):
            raise RuntimeError(
                f"restore operation {op_id} is in stage {st!r}, not needs_verification; use resume for that stage"
            )
        return (op_log, st)

    _load_and_check()
    with _backup_destination_lock(target_blobs):
        op_log, stage = _load_and_check()
        work_dir = _make_private_dir(
            pkg_dir.parent / f".restore_work_{uuid.uuid4().hex}"
        )
        try:
            prepared = _prepare_restore_package(
                pkg_dir,
                work_dir,
                keyring=keyring,
                allow_stub=allow_stub,
                source_ident=source_ident,
                target_ident=target_ident,
                check_source_cluster=False,
            )
            if prepared.package_digest != op_log.get("package_digest"):
                raise RuntimeError(
                    "restore verification refused: package digest mismatch with the restore operation log"
                )
            inventory = (
                _blob_tar_inventory(prepared.blobs_tar)[0]
                if prepared.blobs_tar is not None
                else {}
            )
            _verify_published_blob_files(target_blobs, inventory)
            if stage == "complete":
                return RestoreResult(
                    ok=True,
                    database_restored=True,
                    blobs_restored=len(inventory),
                    duration_seconds=(
                        datetime.now(timezone.utc) - begun
                    ).total_seconds(),
                    package_size_bytes=prepared.package_size,
                    errors=[],
                    operation_id=op_id,
                    stage="complete",
                )
            if target_ident is None:
                raise RuntimeError(
                    f"restore operation {op_id} remains needs_verification: target database is not reachable"
                )
            empty = _database_is_empty(target_database_url)
            if empty is None:
                raise RuntimeError(
                    f"restore operation {op_id} remains needs_verification: target database empty state could not be determined"
                )
            log_payload = _operation_log_payload(
                operation_id=op_id,
                package_digest=prepared.package_digest,
                target_blobs=target_blobs,
                target_database_url=target_database_url,
                target_ident=target_ident,
                stage=stage,
            )
            if empty:
                _write_restore_operation_log(
                    target_blobs, log_payload, stage="blobs_published"
                )
                return RestoreResult(
                    ok=False,
                    database_restored=False,
                    blobs_restored=len(inventory),
                    duration_seconds=(
                        datetime.now(timezone.utc) - begun
                    ).total_seconds(),
                    package_size_bytes=prepared.package_size,
                    errors=[
                        "target database verified still empty; the restore may be retried via resume"
                    ],
                    operation_id=op_id,
                    stage="blobs_published",
                )
            try:
                _verify_restored_state(
                    target_database_url, target_blobs, inventory, db_reachable=True
                )
            except Exception as exc:
                raise RuntimeError(
                    f"restore operation {op_id} remains needs_verification: {exc}"
                ) from exc
            _write_restore_operation_log(target_blobs, log_payload, stage="complete")
            return RestoreResult(
                ok=True,
                database_restored=True,
                blobs_restored=len(inventory),
                duration_seconds=(datetime.now(timezone.utc) - begun).total_seconds(),
                package_size_bytes=prepared.package_size,
                errors=[],
                operation_id=op_id,
                stage="complete",
            )
        finally:
            _safe_rmtree(work_dir)


def cleanup_restore_operation(
    target_blobs_dir: str | Path, *, operation_id: str
) -> int:
    op_id = _validate_operation_id(operation_id)
    target_blobs = _resolve_restore_target(target_blobs_dir)
    if not target_blobs.is_dir() or _read_restore_operation_log(target_blobs) is None:
        raise RuntimeError(
            f"restore cleanup refused: no restore operation log in target: {target_blobs}"
        )
    removed = 0
    with _backup_destination_lock(target_blobs):
        op_log = _read_restore_operation_log(target_blobs)
        if op_log is None:
            raise RuntimeError(
                f"restore cleanup refused: no restore operation log in target: {target_blobs}"
            )
        _assert_operation_log_matches(
            op_log, operation_id=op_id, target_blobs=target_blobs
        )
        stage = str(op_log.get("stage") or "")
        if stage not in _CLEANUP_ELIGIBLE_RESTORE_STAGES:
            raise RuntimeError(
                f"restore cleanup refused: operation {op_id} is in stage {stage!r}, which does not prove the database commit did not happen"
            )
        staging_name = f"{_RESTORE_STAGING_PREFIX}{op_id}"
        own_files: list[Path] = []
        for path in sorted(target_blobs.rglob("*")):
            rel = path.relative_to(target_blobs)
            first = rel.parts[0]
            if path.is_symlink():
                raise RuntimeError(
                    f"restore cleanup refused: foreign entry in restore target is not part of operation {op_id}: {rel.as_posix()} (symlink)"
                )
            if path.is_dir():
                if (
                    first.startswith(".")
                    and first != staging_name
                    and (first != _RESTORE_OPERATION_LOG_FILENAME)
                    and (
                        not first.startswith(_RESTORE_OPERATION_LOG_FILENAME + ".tmp-")
                    )
                ):
                    raise RuntimeError(
                        f"restore cleanup refused: foreign entry in restore target is not part of operation {op_id}: {rel.as_posix()}"
                    )
                continue
            if (
                first == _RESTORE_OPERATION_LOG_FILENAME
                or first.startswith(_RESTORE_OPERATION_LOG_FILENAME + ".tmp-")
                or first == staging_name
                or (
                    path.name.endswith(".blob")
                    and (not any((part.startswith(".") for part in rel.parts)))
                )
            ):
                own_files.append(path)
            else:
                raise RuntimeError(
                    f"restore cleanup refused: foreign file in restore target is not part of operation {op_id}: {rel.as_posix()}"
                )
        for path in own_files:
            path.unlink()
            removed += 1
        staging_dir = target_blobs / staging_name
        if staging_dir.is_dir():
            shutil.rmtree(staging_dir)
        for dirpath in sorted(
            (p for p in target_blobs.rglob("*") if p.is_dir()),
            key=lambda p: len(p.parts),
            reverse=True,
        ):
            try:
                dirpath.rmdir()
            except OSError:
                pass
        _fsync_dir(target_blobs)
    return removed
