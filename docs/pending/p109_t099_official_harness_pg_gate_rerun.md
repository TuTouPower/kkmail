---
pid: "p109"
slug: "t099_official_harness_pg_gate_rerun"
status: "closed"
resolution: "resolved"
reason: "t102 链尾官方 PG 全量 2458 通过、0 失败、2 项环境条件跳过，退出码 0（运行 b184660c36c0465a95cf58bbe969327e）。复验集成 Alembic head 20261129_0009。t099 迁移执行器 7 项全过，原两条迁移和四条 t095 就绪失败在全量中均通过。"
fix_ref: "t101"
---
# p109 t099 官方 harness 后端全量 PG 套件复跑（云端无 Docker 未执行）

- 来源：t099 云端执行环境限制（2026-11-29）。
- 内容：t099 的 AC 已在云端自备的真实 PostgreSQL 16.6（theseus-rs 便携包，仓库固定 SHA-256）上实测通过——新增 `tests/mail_core/test_t099_migration_executor.py` 7 条与迁移相关回归套件（`test_startup_migrations`、`test_migration_validation`、`test_legacy_migration`、`tests/scripts/test_migrate_to_unified_baseline.py` 35 条、`test_t096` AC-001 两条）均以与提交版一致的副本在官方守卫链外执行。但云端 VM 无 Docker，官方 harness 的所有权守卫（`scripts/test_pg_runtime.py` 的 `guard_database`，硬绑 Docker 容器所有权记录）无法满足，后端全量 PG 套件（`scripts/run-mail-core-tests.sh run`）未在官方 harness 下执行。待 t099 集成到 Mac 主干时，在官方 harness 下复跑后端全量 PG 套件（含 t097 若新增 Alembic revision 后的集成 head 复验），通过后关闭本条。
- 处理：t101；resolution=resolved；reason=t102 链尾官方 PG 全量 2458 通过、0 失败、2 项环境条件跳过，退出码 0（运行 b184660c36c0465a95cf58bbe969327e）。复验集成 Alembic head 20261129_0009。t099 迁移执行器 7 项全过，原两条迁移和四条 t095 就绪失败在全量中均通过。
- `test_migration_validation.py` 的 `test_narrow_conversion_failure_rolls_back_on_postgres` 与 `test_concurrent_narrow_conversion_is_serialized_on_postgres` 均在降级执行 `DROP TABLE accounts` 时被 `account_patrol_state_account_id_fkey` 阻止，报 `DependentObjectsStillExist`。`p108` 定向复现两项失败。
- `test_t095_combined_regression.py::test_t095_ac007_combined_idle_fallback_outbox_resync_and_embedded_readiness_recovery`、`test_t095_runtime_and_recovery.py::test_finding7_pg_ready_ttl_expiry_and_zero_rollback_sql` 和 `test_t095_runtime_and_recovery.py::test_ac006_sigkill_subprocess_crash_recovery` 预期 `/ready` 返回 200，实际返回 503。
- `test_t095_runtime_and_recovery.py::test_finding7_pg_ready_fault_injection_and_zero_rollback` 预期 `/ready` 的 503 原因为 `worker_not_running`，实际为 `schema_out_of_date`。上述四项 t095 用例在 `p107` 定向均通过。
