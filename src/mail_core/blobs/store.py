from __future__ import annotations
import hashlib
import os
import re
import tempfile
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from mail_core.blobs.crypto import (
    CHUNK_SIZE as _CRYPTO_CHUNK_SIZE,
    BlobCryptoError,
    BlobIntegrityError,
    Keyring,
    iter_unwrap,
    iter_wrap,
    load_keyring_from_env,
    read_key_version,
    wrap,
)
from mail_core.blobs.private_fs import fsync_dir, make_private_dir

_HEX64 = re.compile("^[0-9a-f]{64}$")


class InvalidBlobDigest(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class BlobWriteResult:
    content_sha256: str
    size_bytes: int
    storage_path: str
    key_version: int


class BlobStore:
    def __init__(
        self,
        root: str | Path,
        *,
        key_version: int | None = None,
        keyring: Keyring | None = None,
    ) -> None:
        self.root = Path(root)
        self.keyring = keyring or load_keyring_from_env()
        self.key_version = (
            key_version if key_version is not None else self.keyring.active_version
        )
        make_private_dir(self.root)
        self._put_locks: dict[str, threading.Lock] = {}
        self._put_locks_guard = threading.Lock()

    def _lock_for_digest(self, digest: str) -> threading.Lock:
        with self._put_locks_guard:
            return self._put_locks.setdefault(digest, threading.Lock())

    def hash_plaintext(self, data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def _normalize_digest(self, digest: str) -> str:
        d = (digest or "").lower().strip()
        if not _HEX64.match(d):
            raise InvalidBlobDigest("content digest must be 64 hex chars")
        return d

    def _rel_path(self, digest: str) -> str:
        d = self._normalize_digest(digest)
        return f"{d[:2]}/{d[2:4]}/{d}.blob"

    def path_for(self, digest: str) -> Path:
        rel = self._rel_path(digest)
        full = (self.root / rel).resolve()
        if self.root.resolve() not in full.parents:
            raise InvalidBlobDigest("resolved path escapes blob root")
        return full

    def exists(self, digest: str) -> bool:
        return self.path_for(digest).is_file()

    def _verify_existing(
        self, dest: Path, digest: str, rel: str
    ) -> BlobWriteResult | None:
        if not dest.is_file():
            return None
        try:
            with dest.open("rb") as fh:
                disk_version = read_key_version(fh)
                fh.seek(0)
                h = hashlib.sha256()
                for chunk in iter_unwrap(fh, keyring=self.keyring):
                    h.update(chunk)
                if h.hexdigest() != digest:
                    raise BlobIntegrityError("existing blob hash mismatch")
            return BlobWriteResult(digest, dest.stat().st_size, rel, disk_version)
        except BlobCryptoError:
            return None

    def put(self, data: bytes) -> BlobWriteResult:
        digest = self.hash_plaintext(data)
        with self._lock_for_digest(digest):
            rel = self._rel_path(digest)
            dest = self.root / rel
            existing = self._verify_existing(dest, digest, rel)
            if existing is not None:
                return existing
            make_private_dir(dest.parent.parent)
            make_private_dir(dest.parent)
            payload = wrap(data, keyring=self.keyring, key_version=self.key_version)
            fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=".tmp-")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(payload)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_name, dest)
                fsync_dir(dest.parent)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
            return BlobWriteResult(digest, len(payload), rel, self.key_version)

    def put_streaming(self, chunks) -> BlobWriteResult:
        if isinstance(chunks, (bytes, bytearray, memoryview)):
            chunks = [chunks]
        hasher = hashlib.sha256()
        fd, spool_name = tempfile.mkstemp(dir=self.root, prefix=".spool-")
        try:
            with os.fdopen(fd, "wb") as spool:
                for piece in chunks:
                    view = memoryview(piece)
                    hasher.update(view)
                    spool.write(view)
                spool.flush()
                os.fsync(spool.fileno())
            digest = hasher.hexdigest()
            with self._lock_for_digest(digest):
                rel = self._rel_path(digest)
                dest = self.root / rel
                existing = self._verify_existing(dest, digest, rel)
                if existing is not None:
                    return existing
                make_private_dir(dest.parent.parent)
                make_private_dir(dest.parent)
                out_fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=".tmp-")
                size = 0
                try:
                    with (
                        os.fdopen(out_fd, "wb") as out,
                        Path(spool_name).open("rb") as fh,
                    ):
                        for piece in iter_wrap(
                            iter(lambda: fh.read(_CRYPTO_CHUNK_SIZE), b""),
                            keyring=self.keyring,
                            key_version=self.key_version,
                        ):
                            out.write(piece)
                            size += len(piece)
                        out.flush()
                        os.fsync(out.fileno())
                    os.replace(tmp_name, dest)
                    fsync_dir(dest.parent)
                except Exception:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
                    raise
                return BlobWriteResult(digest, size, rel, self.key_version)
        finally:
            try:
                os.unlink(spool_name)
            except OSError:
                pass

    def get(self, digest: str) -> bytes:
        return b"".join(self.iter_plaintext(digest))

    def get_with_version(self, digest: str) -> tuple[bytes, int]:
        d = self._normalize_digest(digest)
        with self.path_for(d).open("rb") as fh:
            version = read_key_version(fh)
        return (b"".join(self.iter_plaintext(d)), version)

    def iter_plaintext(self, digest: str) -> Iterator[bytes]:
        d = self._normalize_digest(digest)
        h = hashlib.sha256()
        with self.path_for(d).open("rb") as fh:
            for chunk in iter_unwrap(fh, keyring=self.keyring):
                h.update(chunk)
                yield chunk
        if h.hexdigest() != d:
            raise BlobIntegrityError("blob content does not match its digest")

    def open_verified(self, digest: str):
        spool = tempfile.TemporaryFile()
        try:
            for chunk in self.iter_plaintext(digest):
                spool.write(chunk)
            spool.seek(0)
            return spool
        except BaseException:
            spool.close()
            raise

    def iter_plaintext_verified(self, digest: str) -> Iterator[bytes]:
        with self.open_verified(digest) as spool:
            yield from iter(lambda: spool.read(64 * 1024), b"")
