"""t096 unit tests updated for t0243: budget derivation and import hygiene.

The former liveness-stamp and DB-heartbeat readiness tests were retired with
mail_core.liveness / worker.heartbeat (readiness is now coordinator state).
"""

from __future__ import annotations

import ast
from pathlib import Path

from mail_core import runtime_budget
from mail_core.config.loader import load_config
from mail_core.sync.idle_policy import IdleWatcherConfig

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ac004_load_config_and_idle_watcher_config_derive_all_budget_defaults():
    cfg = load_config({})
    assert cfg.db_pool_size == runtime_budget.DEFAULT_DB_POOL_SIZE
    assert cfg.db_max_overflow == runtime_budget.DEFAULT_DB_MAX_OVERFLOW
    assert cfg.total_slots == runtime_budget.DEFAULT_TOTAL_SLOTS
    assert cfg.background_start_slot == runtime_budget.DEFAULT_BACKGROUND_START_SLOT
    assert cfg.idle_quota == runtime_budget.DEFAULT_IDLE_QUOTA
    assert IdleWatcherConfig().quota == runtime_budget.DEFAULT_IDLE_QUOTA

    loader_src = (REPO_ROOT / "src/mail_core/config/loader.py").read_text()
    tree = ast.parse(loader_src)
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg in (
            "db_pool_size",
            "db_max_overflow",
            "total_slots",
            "background_start_slot",
            "idle_quota",
        ):
            assert isinstance(node.value, ast.Call)
            default_arg = node.value.args[1]
            assert isinstance(default_arg, ast.Attribute), (
                f"{node.arg} default in loader.py must come from runtime_budget, got {ast.dump(default_arg)}"
            )
            assert isinstance(default_arg.value, ast.Name) and default_arg.value.id == "runtime_budget"


def test_ac003_patrol_and_readiness_avoid_runtime_dunder_import():
    for rel in ("src/mail_core/sync/patrol.py", "src/mail_core/readiness.py"):
        src = (REPO_ROOT / rel).read_text()
        assert "__import__" not in src, f"{rel} still contains __import__"
