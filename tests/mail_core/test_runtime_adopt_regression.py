"""Focused regression tests for adopted runtime review findings."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from mail_core.config import ConfigError, load_config, reset_config
from mail_core.security import auth as auth_module

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = str(REPO_ROOT / "src")


@pytest.fixture(autouse=True)
def _clean_config():
    reset_config()
    yield
    reset_config()


# Retired (t0242): the sidecar handshake tests (KKMAIL_SIDECAR_READY bound-port
# writeback, port-0 allowance, _sidecar_address_family) and the win32/msvcrt
# bootstrap-lock test endorsed the removed Electron desktop runtime. They are
# deleted wholesale; the web-only replacement contract lives in
# test_web_only_runtime.py and the POSIX bootstrap lock is pinned below.


def test_port_zero_rejected_with_or_without_legacy_sidecar_flag():
    with pytest.raises(ConfigError, match="invalid port: 0"):
        load_config({"MAIL_CORE_PORT": "0"})
    with pytest.raises(ConfigError, match="invalid port: 0"):
        load_config({"MAIL_CORE_PORT": "0", "KKMAIL_SIDECAR": "1"})


def test_bootstrap_lock_acquires_and_releases(tmp_path):
    import fcntl

    import mail_core.runtime.bootstrap as bootstrap

    secrets_dir = tmp_path / "secrets"
    with bootstrap._bootstrap_lock(secrets_dir):
        lock_path = secrets_dir / ".bootstrap.lock"
        assert lock_path.is_file()
        # Nested acquisition on the same thread is re-entrant.
        with bootstrap._bootstrap_lock(secrets_dir):
            pass
    # After release a fresh descriptor can take the exclusive lock.
    fd = os.open(lock_path, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def test_password_hash_write_fsyncs_parent_directory_after_replace(tmp_path, monkeypatch):
    fsynced = []
    real_fsync = os.fsync

    def tracking_fsync(fd):
        fsynced.append(fd)
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", tracking_fsync)
    target = tmp_path / "nested" / "login-password.bcrypt"
    payload = b"$2b$" + b"x" * 56
    auth_module._write_password_hash_file(target, payload)
    assert len(fsynced) == 2
    assert target.read_bytes() == payload


def test_password_hash_write_closes_fd_and_removes_tmp_on_open_failure(tmp_path, monkeypatch):
    opened = {}
    closed = []
    real_os_open = os.open
    real_os_close = os.close

    def tracking_open(path, flags, *args, **kwargs):
        fd = real_os_open(path, flags, *args, **kwargs)
        opened["fd"] = fd
        return fd

    def tracking_close(fd):
        closed.append(fd)
        return real_os_close(fd)

    def fail_open(*args, **kwargs):
        raise OSError("simulated open(fd) failure")

    monkeypatch.setattr(os, "open", tracking_open)
    monkeypatch.setattr(os, "close", tracking_close)
    monkeypatch.setattr(auth_module, "open", fail_open, raising=False)

    with pytest.raises(OSError, match="simulated open"):
        auth_module._write_password_hash_file(
            tmp_path / "login-password.bcrypt", b"hash"
        )

    assert opened.get("fd") is not None
    assert closed == [opened["fd"]]
    assert list(tmp_path.glob(".*tmp*")) == []
