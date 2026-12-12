from __future__ import annotations
import os
import struct
import uuid
from pathlib import Path
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from mail_core.blobs.crypto import parse_versioned_key_map
from mail_core.blobs.private_fs import set_private_file

MAGIC = b"KKBK"
NONCE_LEN = 12
HEADER_LEN = 4 + 4 + NONCE_LEN
TAG_LEN = 16
MIN_PAYLOAD_LEN = HEADER_LEN + TAG_LEN
CHUNK_SIZE = 64 * 1024


class BackupCryptoError(Exception):
    pass


def load_backup_keyring(env: dict[str, str] | None = None) -> dict[int, bytes]:
    return parse_versioned_key_map(
        os.environ if env is None else env,
        json_var="MAIL_CORE_BACKUP_KEYS",
        single_var="MAIL_CORE_BACKUP_KEY",
        error_cls=BackupCryptoError,
        missing_message="MAIL_CORE_BACKUP_KEY or MAIL_CORE_BACKUP_KEYS required to encrypt backups",
    )


def load_backup_key(env: dict[str, str] | None = None) -> tuple[bytes, int]:
    env_map = os.environ if env is None else env
    keys = load_backup_keyring(env_map)
    version_text = env_map.get("MAIL_CORE_BACKUP_KEY_VERSION")
    try:
        version = int(version_text) if version_text else max(keys)
    except (TypeError, ValueError) as exc:
        raise BackupCryptoError(
            "MAIL_CORE_BACKUP_KEY_VERSION must be an integer"
        ) from exc
    if version not in keys:
        raise BackupCryptoError(f"backup key version {version} missing")
    return (keys[version], version)


def encrypt_bytes(plaintext: bytes, *, key: bytes, key_version: int) -> bytes:
    nonce = os.urandom(NONCE_LEN)
    aad = MAGIC + struct.pack(">I", key_version)
    return aad + nonce + AESGCM(key).encrypt(nonce, plaintext, associated_data=aad)


def decrypt_bytes(payload: bytes, *, keyring: dict[int, bytes]) -> tuple[bytes, int]:
    if len(payload) < MIN_PAYLOAD_LEN or payload[:4] != MAGIC:
        raise BackupCryptoError("not a KKBK backup blob")
    version = struct.unpack(">I", payload[4:8])[0]
    if version not in keyring:
        raise BackupCryptoError(f"unknown backup key version {version}")
    aad = MAGIC + struct.pack(">I", version)
    return (
        AESGCM(keyring[version]).decrypt(
            payload[8:HEADER_LEN], payload[HEADER_LEN:], associated_data=aad
        ),
        version,
    )


def encrypt_file(
    src_path: Path, dst_path: Path, *, key: bytes, key_version: int
) -> None:
    if not src_path.is_file():
        raise BackupCryptoError(f"source file not found: {src_path}")
    nonce = os.urandom(NONCE_LEN)
    aad = MAGIC + struct.pack(">I", key_version)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(aad)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    temp_dst = dst_path.parent / f".tmp_{dst_path.name}_{uuid.uuid4().hex}"
    try:
        fd = os.open(temp_dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 384)
        with os.fdopen(fd, "wb") as f_out, src_path.open("rb") as f_in:
            f_out.write(aad + nonce)
            for chunk in iter(lambda: f_in.read(CHUNK_SIZE), b""):
                ct = encryptor.update(chunk)
                if ct:
                    f_out.write(ct)
            final_ct = encryptor.finalize()
            if final_ct:
                f_out.write(final_ct)
            f_out.write(encryptor.tag)
            f_out.flush()
            os.fsync(f_out.fileno())
        os.replace(temp_dst, dst_path)
        set_private_file(dst_path)
    finally:
        temp_dst.unlink(missing_ok=True)


def decrypt_file(src_path: Path, dst_path: Path, *, keyring: dict[int, bytes]) -> int:
    if not src_path.is_file():
        raise BackupCryptoError(f"source file not found: {src_path}")
    with src_path.open("rb") as f_in:
        f_in.seek(0, os.SEEK_END)
        src_size = f_in.tell()
        if src_size < MIN_PAYLOAD_LEN:
            raise BackupCryptoError("not a KKBK backup blob")
        f_in.seek(0)
        header = f_in.read(HEADER_LEN)
        if len(header) < HEADER_LEN or header[:4] != MAGIC:
            raise BackupCryptoError("not a KKBK backup blob")
        version = struct.unpack(">I", header[4:8])[0]
        if version not in keyring:
            raise BackupCryptoError(f"unknown backup key version {version}")
        f_in.seek(-TAG_LEN, os.SEEK_END)
        tag = f_in.read(TAG_LEN)
        f_in.seek(HEADER_LEN)
        decryptor = Cipher(
            algorithms.AES(keyring[version]), modes.GCM(header[8:HEADER_LEN], tag)
        ).decryptor()
        decryptor.authenticate_additional_data(MAGIC + struct.pack(">I", version))
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        temp_dst = dst_path.parent / f".tmp_{dst_path.name}_{uuid.uuid4().hex}"
        try:
            fd = os.open(temp_dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 384)
            with os.fdopen(fd, "wb") as f_out:
                bytes_left = src_size - MIN_PAYLOAD_LEN
                while bytes_left > 0:
                    read_len = min(CHUNK_SIZE, bytes_left)
                    chunk = f_in.read(read_len)
                    if len(chunk) != read_len:
                        raise BackupCryptoError("truncated backup ciphertext")
                    bytes_left -= len(chunk)
                    pt = decryptor.update(chunk)
                    if pt:
                        f_out.write(pt)
                final_pt = decryptor.finalize()
                if final_pt:
                    f_out.write(final_pt)
                f_out.flush()
                os.fsync(f_out.fileno())
            os.replace(temp_dst, dst_path)
            set_private_file(dst_path)
            return version
        except InvalidTag as exc:
            raise BackupCryptoError(
                f"backup decryption failed: tag verification failed: {exc}"
            ) from exc
        finally:
            temp_dst.unlink(missing_ok=True)
