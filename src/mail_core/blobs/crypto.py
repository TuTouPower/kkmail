from __future__ import annotations
import base64
import binascii
import io
import json
import os
import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import BinaryIO
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"KKMS"
NONCE_PREFIX_LEN = 8
HEADER_LEN = 4 + 4 + NONCE_PREFIX_LEN
CHUNK_SIZE = 64 * 1024
TAG_LEN = 16


class BlobCryptoError(Exception):
    pass


class BlobIntegrityError(BlobCryptoError):
    pass


@dataclass(frozen=True, slots=True)
class Keyring:
    keys: dict[int, bytes]
    active_version: int

    def get(self, version: int) -> bytes:
        try:
            return self.keys[version]
        except KeyError as exc:
            raise BlobCryptoError(f"unknown blob key version {version}") from exc


def decode_aes256_b64_key(
    raw: str, *, variable: str, error_cls: type[Exception] = BlobCryptoError
) -> bytes:
    try:
        key = base64.b64decode(raw, validate=True)
    except (binascii.Error, TypeError, ValueError) as exc:
        raise error_cls(f"{variable} must contain valid base64") from exc
    if len(key) != 32:
        raise error_cls(f"{variable} must encode 32 bytes (AES-256)")
    return key


def parse_versioned_key_map(
    env: dict[str, str],
    *,
    json_var: str,
    single_var: str,
    error_cls: type[Exception],
    missing_message: str,
) -> dict[int, bytes]:
    keys: dict[int, bytes] = {}
    blob = env.get(json_var)
    if blob:
        try:
            entries = json.loads(blob)
        except (json.JSONDecodeError, TypeError) as exc:
            raise error_cls(f"{json_var} must contain a valid JSON object") from exc
        if not isinstance(entries, dict):
            raise error_cls(f"{json_var} must contain a JSON object")
        for version_text, encoded_key in entries.items():
            try:
                version = int(version_text)
            except (TypeError, ValueError) as exc:
                raise error_cls(f"{json_var} must use integer key versions") from exc
            keys[version] = decode_aes256_b64_key(
                encoded_key, variable=json_var, error_cls=error_cls
            )
    if env.get(single_var):
        single_key = decode_aes256_b64_key(
            env[single_var], variable=single_var, error_cls=error_cls
        )
        if 1 in keys and keys[1] != single_key:
            raise error_cls(f"{single_var} conflicts with {json_var} version 1")
        keys[1] = single_key
    if not keys:
        raise error_cls(missing_message)
    return keys


def load_keyring_from_env(env: dict[str, str] | None = None) -> Keyring:
    env_map = os.environ if env is None else env
    keys = parse_versioned_key_map(
        env_map,
        json_var="MAIL_CORE_BLOB_KEYS",
        single_var="MAIL_CORE_BLOB_KEY_V1",
        error_cls=BlobCryptoError,
        missing_message="blob encryption keys required: set MAIL_CORE_BLOB_KEYS or MAIL_CORE_BLOB_KEY_V1",
    )
    ver_var = (
        "MAIL_CORE_BLOB_KEY_VERSION"
        if env_map.get("MAIL_CORE_BLOB_KEY_VERSION")
        else "MAIL_CORE_BLOB_ACTIVE_VERSION"
    )
    ver_text = env_map.get("MAIL_CORE_BLOB_KEY_VERSION") or env_map.get(
        "MAIL_CORE_BLOB_ACTIVE_VERSION"
    )
    try:
        active = int(ver_text) if ver_text else max(keys)
    except (TypeError, ValueError) as exc:
        raise BlobCryptoError(f"{ver_var} must be an integer") from exc
    if active not in keys:
        raise BlobCryptoError(f"active key version {active} missing from keyring")
    return Keyring(keys=keys, active_version=active)


def _aad(header: bytes, index: int, final: bool) -> bytes:
    return header + struct.pack(">IB", index, 1 if final else 0)


def _nonce(prefix: bytes, index: int) -> bytes:
    return prefix + struct.pack(">I", index)


def iter_wrap(
    chunks: Iterable[bytes], *, keyring: Keyring, key_version: int | None = None
) -> Iterator[bytes]:
    version = key_version if key_version is not None else keyring.active_version
    aead = AESGCM(keyring.get(version))
    prefix = os.urandom(NONCE_PREFIX_LEN)
    header = MAGIC + struct.pack(">I", version) + prefix
    yield header
    index = 0
    buf = bytearray()
    pending: memoryview | None = None
    it = iter(chunks)
    exhausted = False
    while True:
        while len(buf) < CHUNK_SIZE and (not exhausted):
            if pending is None:
                try:
                    pending = memoryview(next(it))
                except StopIteration:
                    exhausted = True
                    break
                if len(pending) == 0:
                    pending = None
                    continue
            take = min(CHUNK_SIZE - len(buf), len(pending))
            buf += pending[:take]
            pending = pending[take:] if take < len(pending) else None
        final = exhausted
        ct = aead.encrypt(_nonce(prefix, index), bytes(buf), _aad(header, index, final))
        buf.clear()
        yield (struct.pack(">I", len(ct)) + ct)
        index += 1
        if final:
            return
        if index >= 4294967295:
            raise BlobCryptoError("blob too large")


def wrap(
    plaintext: bytes, *, keyring: Keyring, key_version: int | None = None
) -> bytes:
    return b"".join(iter_wrap([plaintext], keyring=keyring, key_version=key_version))


def read_key_version(fh: BinaryIO) -> int:
    header = fh.read(HEADER_LEN)
    if len(header) < HEADER_LEN or header[:4] != MAGIC:
        raise BlobIntegrityError("not an encrypted kkmail blob (missing KKMS header)")
    return struct.unpack(">I", header[4:8])[0]


def iter_unwrap(fh: BinaryIO, *, keyring: Keyring) -> Iterator[bytes]:
    header = fh.read(HEADER_LEN)
    if len(header) < HEADER_LEN or header[:4] != MAGIC:
        raise BlobIntegrityError("not an encrypted kkmail blob (missing KKMS header)")
    version = struct.unpack(">I", header[4:8])[0]
    prefix = header[8:HEADER_LEN]
    aead = AESGCM(keyring.get(version))
    index = 0
    while True:
        raw_len = fh.read(4)
        if len(raw_len) != 4:
            raise BlobIntegrityError("ciphertext truncated")
        (ct_len,) = struct.unpack(">I", raw_len)
        if ct_len < TAG_LEN or ct_len > CHUNK_SIZE + TAG_LEN:
            raise BlobIntegrityError("invalid frame length")
        ct = fh.read(ct_len)
        if len(ct) != ct_len:
            raise BlobIntegrityError("ciphertext truncated")
        try:
            pt = aead.decrypt(_nonce(prefix, index), ct, _aad(header, index, False))
            final = False
        except InvalidTag:
            try:
                pt = aead.decrypt(_nonce(prefix, index), ct, _aad(header, index, True))
            except InvalidTag as exc:
                raise BlobIntegrityError("blob authentication failed") from exc
            final = True
        yield pt
        index += 1
        if final:
            if fh.read(1):
                raise BlobIntegrityError("trailing data after final frame")
            return


def unwrap(payload: bytes, *, keyring: Keyring) -> tuple[bytes, int]:
    fh = io.BytesIO(payload)
    version = read_key_version(fh)
    fh.seek(0)
    return (b"".join(iter_unwrap(fh, keyring=keyring)), version)
