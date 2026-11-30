"""p082: pin_base_images must not bootstrap through a daemon-pulled container image."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "pin_base_images.sh"
LOCK = ROOT / "config" / "base_images.lock"
POLICY = ROOT / "config" / "containers" / "skopeo-policy.json"


def script_text() -> str:
    lines = [
        line for line in SCRIPT.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    ]
    return "\n".join(lines)


def lock_data() -> dict:
    return json.loads(LOCK.read_text(encoding="utf-8"))


def test_script_has_no_container_bootstrap():
    text = script_text()
    assert "docker run" not in text
    assert "alpine:latest" not in text


def test_script_uses_checksum_pinned_host_tool_into_daemon():
    text = script_text()
    assert "docker-daemon:" in text
    assert "--policy" in text
    assert "--override-os" in text
    assert "expected_sha" in text
    assert "KKMAIL_PIN_PROXY" in text


def test_lock_pins_skopeo_for_supported_hosts():
    tools = lock_data()["_tools"]["skopeo"]
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", tools["version"])
    assert "{os}" in tools["base_url"] and "{arch}" in tools["base_url"]
    checksums = tools["sha256"]
    assert {"darwin_arm64", "darwin_amd64", "linux_arm64", "linux_amd64"} <= set(checksums)
    for value in checksums.values():
        assert re.fullmatch(r"[0-9a-f]{64}", value)


def test_trust_policy_is_tracked():
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    assert policy["default"] == [{"type": "insecureAcceptAnything"}]


# --- t112: host/daemon architecture normalization captured from real argv ------------

import hashlib
import os
import shutil
import subprocess
import sys

import pytest

DOCKER_SOCKET = Path("/var/run/docker.sock")


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def _bootstrap_fixture(tmp_path: Path, *, host_os: str, host_arch: str, daemon_arch: str):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "config" / "containers").mkdir(parents=True)
    shutil.copyfile(SCRIPT, repo / "scripts" / "pin_base_images.sh")
    shutil.copyfile(POLICY, repo / "config" / "containers" / "skopeo-policy.json")

    capture = tmp_path / "skopeo-argv.txt"
    tool = repo / ".scratch" / "tools" / f"skopeo-v1.16.0-{host_os}_{'amd64' if host_arch in ('x86_64', 'amd64') else 'arm64'}"
    tool.parent.mkdir(parents=True)
    _write_executable(
        tool,
        "#!/bin/sh\n"
        "{\n"
        "  for arg in \"$@\"; do printf '%s\\n' \"$arg\"; done\n"
        "  printf '%s\\n' '---'\n"
        "} >> \"$SKOPEO_CAPTURE\"\n",
    )
    digest = hashlib.sha256(tool.read_bytes()).hexdigest()
    lock = {
        "example/app:tag": "sha256:" + "a" * 64,
        "_tools": {"skopeo": {
            "version": "1.16.0",
            "base_url": "https://example.invalid/skopeo-{os}-{arch}",
            "sha256": {f"{host_os}_amd64": digest, f"{host_os}_arm64": digest},
        }},
    }
    (repo / "config" / "base_images.lock").write_text(json.dumps(lock), encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_executable(
        fake_bin / "uname",
        "#!/bin/sh\n"
        f"if [ \"$1\" = \"-s\" ]; then echo '{host_os}'; else echo '{host_arch}'; fi\n",
    )
    _write_executable(
        fake_bin / "docker",
        "#!/bin/sh\n"
        "if [ \"$1\" = \"info\" ]; then echo 'linux "
        + daemon_arch
        + "'; exit 0; fi\n"
        "if [ \"$1\" = \"image\" ]; then echo 'example/app@sha256:"
        + "a" * 64
        + "'; exit 0; fi\n"
        "exit 0\n",
    )
    env = os.environ.copy()
    env.update(
        PATH=f"{fake_bin}{os.pathsep}{env.get('PATH', '')}",
        SKOPEO_CAPTURE=str(capture),
        KKMAIL_PIN_PROXY="",
    )
    return repo, env, capture


@pytest.mark.skipif(not DOCKER_SOCKET.exists(), reason="pin_base_images requires the docker socket path")
@pytest.mark.parametrize("host_os,host_arch,daemon_arch,expected", [
    ("darwin", "x86_64", "x86_64", "amd64"),
    ("darwin", "x86_64", "amd64", "amd64"),
    ("linux", "aarch64", "aarch64", "arm64"),
    ("darwin", "arm64", "arm64", "arm64"),
    ("linux", "x86_64", "aarch64", "arm64"),
    ("linux", "aarch64", "x86_64", "amd64"),
])
def test_skopeo_override_arch_uses_normalized_daemon_architecture(
        tmp_path, host_os, host_arch, daemon_arch, expected):
    repo, env, capture = _bootstrap_fixture(
        tmp_path, host_os=host_os, host_arch=host_arch, daemon_arch=daemon_arch)
    result = subprocess.run(["bash", str(repo / "scripts" / "pin_base_images.sh")],
                            cwd=repo, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    argv = capture.read_text(encoding="utf-8").splitlines()
    assert "--override-arch" in argv
    assert argv[argv.index("--override-arch") + 1] == expected
    assert argv[argv.index("--override-os") + 1] == "linux"


@pytest.mark.skipif(not DOCKER_SOCKET.exists(), reason="pin_base_images requires the docker socket path")
def test_unsupported_host_architecture_fails_explicitly(tmp_path):
    repo, env, capture = _bootstrap_fixture(
        tmp_path, host_os="linux", host_arch="riscv64", daemon_arch="riscv64")
    result = subprocess.run(["bash", str(repo / "scripts" / "pin_base_images.sh")],
                            cwd=repo, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert "unsupported host architecture: riscv64" in result.stderr
    assert not capture.exists()
