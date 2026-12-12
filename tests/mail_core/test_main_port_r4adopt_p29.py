"""A216/t0242: port parsing is argparse-validated, and port 0 (the former
desktop-sidecar handshake) is always rejected — no KKMAIL_SIDECAR_READY
line is ever emitted in web-only runtime.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

from mail_core import __main__ as main_module
from mail_core.config import reset_config


@pytest.fixture(autouse=True)
def _ensure_clean_config():
    reset_config()
    yield
    reset_config()


def _install_fake_app(monkeypatch):
    fake_app_module = ModuleType("mail_core.api.app")
    fake_app_module.app = object()
    monkeypatch.setitem(sys.modules, "mail_core.api.app", fake_app_module)
    return fake_app_module


def test_invalid_env_port_is_argparse_error(monkeypatch):
    monkeypatch.setenv("MAIL_CORE_PORT", "not-a-port")
    with pytest.raises(SystemExit) as excinfo:
        main_module.main(["--skip-migrations", "--no-worker"])
    assert excinfo.value.code == 2


def test_invalid_cli_port_is_argparse_error(monkeypatch):
    monkeypatch.delenv("MAIL_CORE_PORT", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        main_module.main(["--port", "eighty", "--skip-migrations", "--no-worker"])
    assert excinfo.value.code == 2


def test_valid_env_port_still_parses(monkeypatch):
    monkeypatch.setenv("MAIL_CORE_PORT", "8123")
    _install_fake_app(monkeypatch)
    captured = {}

    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda _app, **kwargs: captured.update(kwargs))
    main_module.main(["--skip-migrations", "--no-worker"])
    assert captured["port"] == 8123


def test_port_zero_env_rejected_even_with_legacy_sidecar_flag(monkeypatch, capsys):
    monkeypatch.setenv("KKMAIL_SIDECAR", "1")
    monkeypatch.setenv("MAIL_CORE_PORT", "0")
    with pytest.raises(SystemExit) as excinfo:
        main_module.main(["--skip-migrations", "--no-worker"])
    assert excinfo.value.code == 2
    assert "KKMAIL_SIDECAR_READY" not in capsys.readouterr().out


def test_port_zero_cli_rejected_without_sidecar_handshake(monkeypatch, capsys):
    monkeypatch.delenv("KKMAIL_SIDECAR", raising=False)
    monkeypatch.delenv("MAIL_CORE_PORT", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        main_module.main(["--port", "0", "--skip-migrations", "--no-worker"])
    assert excinfo.value.code == 2
    assert "KKMAIL_SIDECAR_READY" not in capsys.readouterr().out


def test_valid_port_runs_web_server_without_sidecar_handshake(monkeypatch, capsys):
    monkeypatch.delenv("KKMAIL_SIDECAR", raising=False)
    _install_fake_app(monkeypatch)
    captured = {}

    import uvicorn

    def fake_run(_app, **kwargs):
        captured.update(kwargs)
        captured["app"] = _app

    monkeypatch.setattr(uvicorn, "run", fake_run)
    main_module.main(["--skip-migrations", "--no-worker", "--port", "8124"])
    assert captured["port"] == 8124
    assert "KKMAIL_SIDECAR_READY" not in capsys.readouterr().out


def test_real_subprocess_web_startup_binds_fixed_port():
    # Replaces the former port-0 sidecar subprocess test: the web server
    # must start through plain uvicorn on its fixed port and never emit
    # the KKMAIL_SIDECAR_READY handshake. Without a database the app
    # lifespan fails after startup begins, so the assertion targets the
    # uvicorn startup lines rather than a successful HTTP bind.
    import threading

    repo_root = Path(__file__).resolve().parent.parent.parent
    src_dir = str(repo_root / "src")

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()

    env = dict(os.environ)
    env.pop("KKMAIL_SIDECAR", None)
    env["MAIL_CORE_PORT"] = str(port)
    env["PYTHONPATH"] = f"{src_dir}:{env.get('PYTHONPATH', '')}".rstrip(":")

    proc = subprocess.Popen(
        [sys.executable, "-m", "mail_core", "--skip-migrations", "--no-worker"],
        cwd=str(repo_root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    lines: list[str] = []

    def drain():
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.append(line)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if any("Started server process" in line for line in lines):
                break
            if proc.poll() is not None and not reader.is_alive():
                break
            time.sleep(0.2)
        assert any("Started server process" in line for line in lines), lines
        assert not any("KKMAIL_SIDECAR_READY" in line for line in lines)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        reader.join(timeout=5)
