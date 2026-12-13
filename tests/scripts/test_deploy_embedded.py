"""Single-container deployment gates (t0242): the embedded stack is the
sole Compose entrypoint, and deploy_embedded.sh enforces
preflight -> sealed backup -> build -> switch -> /ready+/health+SPA
verification, aborting before any switch when a gate fails.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
EMBEDDED_COMPOSE = REPO_ROOT / "docker-compose.embedded.yml"
DEPLOY_EMBEDDED = REPO_ROOT / "scripts" / "deploy_embedded.sh"

_DUMMY_ENV = {
    "POSTGRES_PASSWORD": "valid-pw_123",
    "MAIL_CORE_SECRET_KEY": "test_secret_key_for_compose_config_123456",
    "MAIL_CORE_BLOB_KEY_V1": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
    "MAIL_CORE_BACKUP_KEY": "ZmVkY2JhOTg3NjU0MzIxMGZlZGNiYTk4NzY1NDMyMTA=",
}


def _write_executable(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\nset -Eeuo pipefail\n" + body + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _compose_config(compose_file: Path, *, extra_args: list[str] | None = None) -> dict:
    if shutil.which("docker") is None:
        pytest.skip("docker CLI not installed")
    env = {**os.environ, **_DUMMY_ENV}
    cmd = ["docker", "compose", "-f", str(compose_file), *(extra_args or []), "config"]
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"{' '.join(cmd)} failed:\n{proc.stderr}"
    return yaml.safe_load(proc.stdout)


def test_embedded_compose_is_the_sole_stack_topology():
    raw = yaml.safe_load(EMBEDDED_COMPOSE.read_text(encoding="utf-8"))
    assert set(raw["services"]) == {"postgres", "app", "backup"}
    assert raw["services"]["backup"].get("profiles") == ["maintenance"]

    rendered = _compose_config(EMBEDDED_COMPOSE)
    # Default stack: exactly database + single application compute service.
    assert set(rendered["services"]) == {"postgres", "app"}
    assert raw["services"]["postgres"]["ports"] == ["127.0.0.1:5433:5432"]
    assert "37281:8000" in raw["services"]["app"]["ports"][0]
    assert set(rendered["volumes"]) == {"kkmail_mail_core_pg", "kkmail_mail_core_blobs"}
    assert rendered["services"]["app"]["tmpfs"] == ["/tmp:rw,nosuid,nodev,size=16m"]

    # The former distributed stack and separate backup image are gone.
    assert not (REPO_ROOT / "docker-compose.mail-core.yml").exists()
    assert not (REPO_ROOT / "Dockerfile.mail-core-backup").exists()
    assert not (REPO_ROOT / "scripts" / "deploy_mail_core.sh").exists()
    assert not (REPO_ROOT / "scripts" / "mail-core-chaos-lease.sh").exists()


def test_backup_service_entrypoint_is_python3():
    # The backup service command is `python3 -c <code>`; the app image has
    # no ENTRYPOINT, so the service must declare entrypoint python3 or the
    # container tries to exec a binary literally named "-c" (t0248).
    rendered = _compose_config(EMBEDDED_COMPOSE, extra_args=["--profile", "maintenance"])
    backup = rendered["services"]["backup"]
    assert backup.get("entrypoint") == ["python3"]
    assert backup["command"][0] == "-c"


def _make_fake_repo(tmp_path: Path) -> Path:
    fake_repo = tmp_path / "repo"
    (fake_repo / "scripts" / "lib").mkdir(parents=True)
    (fake_repo / "config").mkdir(parents=True)
    shutil.copy2(DEPLOY_EMBEDDED, fake_repo / "scripts" / "deploy_embedded.sh")
    shutil.copy2(REPO_ROOT / "scripts" / "spa_verify.py", fake_repo / "scripts" / "spa_verify.py")
    shutil.copy2(
        REPO_ROOT / "scripts" / "lib" / "preflight_schema_gate.sh",
        fake_repo / "scripts" / "lib" / "preflight_schema_gate.sh",
    )
    shutil.copy2(REPO_ROOT / "config" / "base_images.lock", fake_repo / "config" / "base_images.lock")
    shutil.copy2(EMBEDDED_COMPOSE, fake_repo / "docker-compose.embedded.yml")
    return fake_repo


def _compose_config_json() -> str:
    return json.dumps(
        {
            "services": {
                "postgres": {
                    "environment": {"POSTGRES_PASSWORD": _DUMMY_ENV["POSTGRES_PASSWORD"]}
                },
                "app": {
                    "environment": {
                        "MAIL_CORE_SECRET_KEY": _DUMMY_ENV["MAIL_CORE_SECRET_KEY"],
                        "MAIL_CORE_BLOB_KEY_V1": _DUMMY_ENV["MAIL_CORE_BLOB_KEY_V1"],
                        "MAIL_CORE_BACKUP_KEY": _DUMMY_ENV["MAIL_CORE_BACKUP_KEY"],
                    }
                },
            }
        },
        separators=(",", ":"),
    )


def _stubbed_env(tmp_path: Path, fake_repo: Path, *, pg_running: bool,
                 preflight_rc: int = 0, export_rc: int = 0, build_rc: int = 0,
                 probe_tables: str = "1", probe_rc: int = 0, spa_rc: int = 0,
                 compose_config_rc: int = 0, real_compose_config: bool = False):
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir(exist_ok=True)
    call_log = tmp_path / "calls.log"
    real_python = shutil.which("python3")
    assert real_python is not None
    real_docker = shutil.which("docker")
    running_word = "true" if pg_running else "false"
    pg_inspect_rc = "0" if pg_running else "1"
    delegate_config = ""
    if real_compose_config:
        assert real_docker is not None
        delegate_config = f'''
if [[ "$1" == "compose" && " $* " == *" config "* ]]; then
  exec "{real_docker}" "$@"
fi
'''
    compose_json = _compose_config_json()

    _write_executable(
        stub_bin / "docker",
        f"""
echo "docker $*" >> "{call_log}"
{delegate_config}
if [[ "$1" == "compose" ]]; then
  case " $* " in
    *" config --format json "*)
      if [[ "{compose_config_rc}" != "0" ]]; then
        echo "required variable POSTGRES_PASSWORD is missing a value" >&2
        exit {compose_config_rc}
      fi
      printf '%s' '{compose_json}'
      exit 0 ;;
    *" config --services "*) printf 'postgres\\napp\\n'; exit 0 ;;
    *" config --images "*) printf 'kkmail_t0242-app:latest\\n'; exit 0 ;;
    *" run --build "*backup*) exit 0 ;;
    *" build app "*) exit {build_rc} ;;
    *" up -d postgres"*) exit 0 ;;
    *" up -d"*) exit 0 ;;
  esac
  exit 0
fi
if [[ "$1" == "image" && "$2" == "inspect" ]]; then exit 0; fi
if [[ "$1" == "image" && "$2" == "tag" ]]; then exit 0; fi
if [[ "$1" == "inspect" && "$2" == "--format" && "$3" == "{{{{.State.Running}}}}" ]]; then
  echo "{running_word}"; exit 0
fi
if [[ "$1" == "inspect" && "$2" == "--format" && "$3" == "{{{{.Image}}}}" ]]; then
  echo "sha256:appimageid"; exit 0
fi
if [[ "$1" == "inspect" && "$2" == "--format" ]]; then
  echo "kkmail_t0242-app:latest"; exit 0
fi
if [[ "$1" == "inspect" && "$2" == "kkmail-mail-core-pg" ]]; then exit {pg_inspect_rc}; fi
if [[ "$1" == "inspect" && "$2" == "kkmail-mail-core-app" ]]; then exit 0; fi
if [[ "$1" == "exec" ]]; then
  case " $* " in
    *" psql "*) printf '%s\\n' "{probe_tables}"; exit {probe_rc} ;;
  esac
  exit 0
fi
exit 0
""",
    )
    _write_executable(stub_bin / "curl", f'echo "curl $*" >> "{call_log}"\nexit 0')
    _write_executable(
        stub_bin / "git",
        """
if [[ "$1" == "rev-parse" ]]; then echo "deadbeef1234"; fi
exit 0
""",
    )
    _write_executable(
        stub_bin / "python3",
        f"""
if [[ "${{1:-}}" == "-m" && "${{2:-}}" == "mail_core" && "${{3:-}}" == "--check-migrations" ]]; then
  echo "preflight" >> "{call_log}"
  echo "database-url ${{MAIL_CORE_DATABASE_URL:-}}" >> "{call_log}"
  exit {preflight_rc}
fi
if [[ "${{1:-}}" == "-m" && "${{2:-}}" == "mail_core.backup.export" ]]; then
  echo "backup-export" >> "{call_log}"
  if [[ "{export_rc}" != "0" ]]; then exit {export_rc}; fi
  backup_dir=""
  while [[ $# -gt 0 ]]; do
    if [[ "$1" == "--backup-dir" ]]; then backup_dir="$2"; shift 2; continue; fi
    shift
  done
  mkdir -p "$backup_dir/package"
  printf 'sealed' > "$backup_dir/package/backup.kkbak"
  exit 0
fi
if [[ "${{1:-}}" == *"/scripts/spa_verify.py" ]]; then
  echo "verified app.js: 42 bytes"
  exit {spa_rc}
fi
exec "{real_python}" "$@"
""",
    )
    env = {
        "PATH": f"{stub_bin}:{os.environ['PATH']}",
        "HOME": os.environ.get("HOME", "/tmp"),
        **_DUMMY_ENV,
    }
    return env, call_log


def _run_deploy(fake_repo: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(fake_repo / "scripts" / "deploy_embedded.sh")],
        cwd=str(fake_repo),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _lines(call_log: Path) -> list[str]:
    return call_log.read_text(encoding="utf-8").splitlines() if call_log.exists() else []


def test_existing_deploy_runs_preflight_backup_build_switch_in_order(tmp_path: Path):
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(tmp_path, fake_repo, pg_running=True)
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode == 0, proc.stderr
    lines = _lines(call_log)

    preflight_idx = lines.index("preflight")
    backup_run_idx = next(i for i, l in enumerate(lines) if "run --build" in l and "backup" in l)
    export_idx = lines.index("backup-export")
    build_idx = next(i for i, l in enumerate(lines) if "build app" in l)
    up_idx = next(i for i, l in enumerate(lines) if l.endswith("up -d"))
    assert preflight_idx < backup_run_idx < export_idx < build_idx < up_idx
    # The switch happens only after the sealed backup was published.
    backups = list((fake_repo / ".scratch").glob("deploy_backup_*/package/backup.kkbak"))
    assert len(backups) == 1
    assert not list((fake_repo / ".scratch").glob(".deploy_backup_staging_*"))


def test_preflight_failure_aborts_before_backup_build_and_switch(tmp_path: Path):
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(tmp_path, fake_repo, pg_running=True, preflight_rc=1)
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode != 0
    lines = _lines(call_log)
    assert "preflight" in lines
    assert not any("run --build" in l for l in lines)
    assert not any("build app" in l for l in lines)
    assert not any(l.endswith("up -d") for l in lines)
    scratch = fake_repo / ".scratch"
    assert not list(scratch.glob("deploy_backup_*")) if scratch.exists() else True


def test_backup_failure_cleans_staging_and_never_publishes(tmp_path: Path):
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(tmp_path, fake_repo, pg_running=True, export_rc=1)
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode != 0
    lines = _lines(call_log)
    assert "backup-export" in lines
    assert not any("build app" in l for l in lines)
    assert not any(l.endswith("up -d") for l in lines)
    scratch = fake_repo / ".scratch"
    assert scratch.is_dir()
    assert not list(scratch.glob("deploy_backup_*"))
    assert not list(scratch.glob(".deploy_backup_staging_*"))


def test_build_failure_after_published_backup_keeps_rollback_source(tmp_path: Path):
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(tmp_path, fake_repo, pg_running=True, build_rc=1)
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode != 0
    lines = _lines(call_log)
    assert not any(l.endswith("up -d") for l in lines)
    backups = list((fake_repo / ".scratch").glob("deploy_backup_*/package/backup.kkbak"))
    assert len(backups) == 1


def test_verified_empty_database_skips_backup(tmp_path: Path):
    # Truly fresh install: postgres not running AND probe finds no
    # alembic_version/accounts tables -> nothing to seal, backup skipped.
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(tmp_path, fake_repo, pg_running=False, probe_tables="0")
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode == 0, proc.stderr
    lines = _lines(call_log)
    pg_up_idx = next(i for i, l in enumerate(lines) if l.endswith("up -d postgres"))
    preflight_idx = lines.index("preflight")
    build_idx = next(i for i, l in enumerate(lines) if "build app" in l)
    up_idx = next(i for i, l in enumerate(lines) if l.endswith("up -d"))
    assert pg_up_idx < preflight_idx < build_idx < up_idx
    assert not any("run --build" in l for l in lines)
    assert "verified-empty database" in proc.stdout


def test_stopped_existing_database_backs_up_before_build(tmp_path: Path):
    # Round-1 review regression (t0242_code_f0001): container stopped but
    # volume holds data (probe finds tables) -> sealed backup is mandatory
    # before build/switch, exactly like a running deployment.
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(tmp_path, fake_repo, pg_running=False, probe_tables="2")
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode == 0, proc.stderr
    lines = _lines(call_log)
    pg_up_idx = next(i for i, l in enumerate(lines) if l.endswith("up -d postgres"))
    preflight_idx = lines.index("preflight")
    backup_run_idx = next(i for i, l in enumerate(lines) if "run --build" in l and "backup" in l)
    build_idx = next(i for i, l in enumerate(lines) if "build app" in l)
    up_idx = next(i for i, l in enumerate(lines) if l.endswith("up -d"))
    assert pg_up_idx < preflight_idx < backup_run_idx < build_idx < up_idx
    backups = list((fake_repo / ".scratch").glob("deploy_backup_*/package/backup.kkbak"))
    assert len(backups) == 1


def test_probe_failure_aborts_before_build_and_switch(tmp_path: Path):
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(tmp_path, fake_repo, pg_running=False, probe_rc=1)
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode != 0
    lines = _lines(call_log)
    assert not any("run --build" in l for l in lines)
    assert not any("build app" in l for l in lines)
    assert not any(l.endswith("up -d") and not l.endswith("up -d postgres") for l in lines)


def test_spa_verification_mismatch_fails_deploy(tmp_path: Path):
    # Round-1 review (t0242_test_f0005): served SPA bytes differing from
    # the image must fail the deploy (non-zero) after the switch, with
    # the published sealed backup retained as rollback source.
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(tmp_path, fake_repo, pg_running=True, spa_rc=1)
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode != 0
    lines = _lines(call_log)
    assert any(l.endswith("up -d") for l in lines)
    backups = list((fake_repo / ".scratch").glob("deploy_backup_*/package/backup.kkbak"))
    assert len(backups) == 1


def _write_env_file(fake_repo: Path, password: str) -> None:
    (fake_repo / ".env").write_text(
        "\n".join(
            [
                f"POSTGRES_PASSWORD={password}",
                "MAIL_CORE_SECRET_KEY=env_file_secret_key_0123456789",
                "MAIL_CORE_BLOB_KEY_V1=ZW52X2ZpbGVfYmxvYl9rZXlfMDEyMzQ1Njc4OQ==",
                "MAIL_CORE_BACKUP_KEY=ZW52X2ZpbGVfYmFja3VwX2tleV8wMTIzNDU2Nzg5",
                "",
            ]
        ),
        encoding="utf-8",
    )


def _without_secret_exports(env: dict) -> dict:
    return {key: value for key, value in env.items() if key not in _DUMMY_ENV}


def test_deploy_reads_secrets_from_repo_env_file(tmp_path: Path):
    # Regression: the documented single-command deploy failed with
    # "POSTGRES_PASSWORD must be set" even though the repo-root .env held
    # every secret. Compose resolves .env for the stack; the script must
    # consume that same resolution instead of demanding shell exports.
    if shutil.which("docker") is None:
        pytest.skip("docker CLI not installed")
    fake_repo = _make_fake_repo(tmp_path)
    _write_env_file(fake_repo, "env_file_pw_123")
    env, call_log = _stubbed_env(
        tmp_path, fake_repo, pg_running=True, real_compose_config=True
    )
    proc = _run_deploy(fake_repo, _without_secret_exports(env))
    assert proc.returncode == 0, proc.stderr
    assert (
        "database-url postgresql+psycopg://kkmail:env_file_pw_123"
        "@127.0.0.1:5433/kkmail_mail"
    ) in _lines(call_log)


def test_exported_secrets_take_precedence_over_repo_env_file(tmp_path: Path):
    # Compose precedence: an explicitly exported variable wins over .env.
    # The script must not silently reload .env over the operator's export.
    if shutil.which("docker") is None:
        pytest.skip("docker CLI not installed")
    fake_repo = _make_fake_repo(tmp_path)
    _write_env_file(fake_repo, "env_file_pw_123")
    env, call_log = _stubbed_env(
        tmp_path, fake_repo, pg_running=True, real_compose_config=True
    )
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode == 0, proc.stderr
    assert (
        "database-url postgresql+psycopg://kkmail:valid-pw_123"
        "@127.0.0.1:5433/kkmail_mail"
    ) in _lines(call_log)


def test_compose_resolution_failure_aborts_before_any_work(tmp_path: Path):
    fake_repo = _make_fake_repo(tmp_path)
    env, call_log = _stubbed_env(
        tmp_path, fake_repo, pg_running=True, compose_config_rc=2
    )
    proc = _run_deploy(fake_repo, env)
    assert proc.returncode != 0
    assert "cannot resolve the stack configuration" in proc.stderr
    lines = _lines(call_log)
    assert "preflight" not in lines
    assert not any("run --build" in line for line in lines)
    assert not any("build app" in line for line in lines)
