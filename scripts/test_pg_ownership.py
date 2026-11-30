"""Process identity, heartbeat and liveness rules for owned test runs.

A test run is active only while a recorded process identity can be proven
alive. Process start markers prevent PID reuse from resurrecting a dead run;
an unverifiable identity is retained (fail-closed) instead of reclaimed.
Wall-clock age is deliberately not part of the decision.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import subprocess
import threading

LOG = logging.getLogger("test_pg_ownership")

HEARTBEAT_INTERVAL_S = 10.0
HEARTBEAT_GRACE_S = 60.0


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def heartbeat_interval_seconds() -> float:
    raw = os.environ.get("KKMAIL_TEST_HEARTBEAT_S", "")
    try:
        value = float(raw) if raw else HEARTBEAT_INTERVAL_S
    except ValueError:
        value = HEARTBEAT_INTERVAL_S
    return max(0.1, value)


def heartbeat_grace_seconds() -> float:
    raw = os.environ.get("KKMAIL_TEST_HEARTBEAT_GRACE_S", "")
    try:
        value = float(raw) if raw else HEARTBEAT_GRACE_S
    except ValueError:
        value = HEARTBEAT_GRACE_S
    return max(value, heartbeat_interval_seconds() * 2)


def pid_alive(pid) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, PermissionError, TypeError, ValueError):
        return False
    return True


def _linux_start_marker(pid: int) -> str | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    end = stat.rfind(")")
    if end < 0:
        return None
    fields = stat[end + 2:].split()
    # /proc/<pid>/stat field 22 (starttime); field 3 is the first after comm.
    return fields[19] if len(fields) > 19 else None


def _ps_start_marker(pid: int) -> str | None:
    # lstart is rendered through the caller's locale/timezone; normalize both
    # so the marker recorded by one process matches later re-verification.
    env = {**os.environ, "LC_ALL": "C", "LC_TIME": "C", "TZ": "UTC"}
    try:
        result = subprocess.run(
            ["ps", "-o", "lstart=", "-p", str(pid)],
            capture_output=True, text=True, timeout=5, env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    marker = result.stdout.strip()
    return marker or None


def process_start_marker(pid) -> str | None:
    """Stable per-process start marker, used to detect PID reuse."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if Path("/proc/self/stat").exists():
        return _linux_start_marker(pid)
    return _ps_start_marker(pid)


def process_identity(pid) -> dict:
    return {"pid": int(pid), "start": process_start_marker(pid) or ""}


def identity_state(identity) -> str:
    """alive / dead / unknown for one recorded process identity."""
    if not isinstance(identity, dict):
        return "unknown"
    try:
        pid = int(identity.get("pid") or 0)
    except (TypeError, ValueError):
        return "unknown"
    if pid <= 0:
        return "unknown"
    if not pid_alive(pid):
        return "dead"
    recorded = identity.get("start") or ""
    current = process_start_marker(pid)
    if not recorded or not current:
        return "unknown"
    return "alive" if current == recorded else "dead"


def parse_timestamp(raw) -> datetime | None:
    try:
        value = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def run_activity(info, *, now=None, check=identity_state) -> str:
    """active / unknown / grace / stale for one registered run.

    - active: a recorded wrapper or pytest child is still the same process.
    - unknown: identity cannot be verified; retain and report degraded.
    - grace: every process is dead but the heartbeat is still fresh; the run
      may be finishing teardown, so retain briefly.
    - stale: every process is dead and the heartbeat grace elapsed.
    """
    now = now or utc_now()
    if not isinstance(info, dict):
        return "unknown"
    processes = info.get("processes") or []
    if not processes and info.get("pid"):
        processes = [{"pid": info["pid"], "start": info.get("start") or ""}]
    states = [check(identity) for identity in processes if isinstance(identity, dict)]
    if "alive" in states:
        return "active"
    if "unknown" in states or not states:
        return "unknown"
    heartbeat = parse_timestamp(info.get("heartbeat_at") or info.get("started_at"))
    if heartbeat is None:
        return "unknown"
    if (now - heartbeat).total_seconds() < heartbeat_grace_seconds():
        return "grace"
    return "stale"


def blocking_activity(activity: str) -> bool:
    """Any state that forbids teardown until it resolves or is explicitly handled."""
    return activity in ("active", "unknown", "grace")


class RunHeartbeat:
    """Daemon heartbeat that keeps a registered run's last_activity current."""

    def __init__(self, run_id, update, *, interval=None):
        self.run_id = run_id
        self.update = update
        self.interval = heartbeat_interval_seconds() if interval is None else interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name=f"test-pg-heartbeat-{self.run_id[:8]}", daemon=True,
        )
        self._thread.start()

    def _run(self):
        while not self._stop.wait(self.interval):
            try:
                if self.update(self.run_id) is False:
                    return
            except Exception:
                LOG.exception("heartbeat update failed run=%s; retrying", self.run_id)

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self.interval + 1.0))
