# Task review t112（reviewer_focus: 测试）

- task：`t112_test_pg_ownership_and_deploy_tooling`
- spec：`docs/tasks/t112_test_pg_ownership_and_deploy_tooling/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：1
- reviewed_at：2026-12-01T01:35:33+08:00

reviewed_scope: 3e7126452d998ac1

## Findings

### t0112_test_f0001 - AC-0002 的心跳持久化与 pytest 子进程身份登记没有有效测试

- 严重度：important
- 锚点：AC-0002（“执行期间 heartbeat 持续更新”“包装器退出但 pytest 子进程仍使用 DB 时按子进程身份保持会话”）
- 位置：`tests/scripts/test_test_pg_session.py:228-238`、`tests/scripts/test_test_pg_runtime.py:209-216`、`tests/scripts/test_test_pg_ownership.py:90-106`
- 问题：`test_wrapper_exit_with_live_pytest_child_keeps_session` 直接伪造 `active_runs[...]["processes"]`，把 `runtime.process_identity(os.getpid())` 当作“仍存活的 pytest 子进程”；`_stub_run_pipeline` 又把 `add_run_process`、`remove_run_process`、`heartbeat_run` 和 `RunHeartbeat` 全部替换为替身，只断言事件顺序。全套测试没有任何一处实际调用 `add_run_process` 或 `heartbeat_run` 并读取回 session，也没有让 `scripts/test_pg_run.py` 的 `child(..., on_spawn=..., on_exit=...)` 真实触发注册；`test_heartbeat_thread_updates_until_unregistered` 也只断言线程至少调用一次回调（`len(calls) >= 1`）。因此如果 `add_run_process` 不落盘、`heartbeat_run` 不更新 `heartbeat_at`/`last_activity`，甚至 `run()` 根本不启动心跳，现有测试仍会全绿；这正好是 AC-0002 明确要求防止的“包装器退出后误回收仍在使用 DB 的 pytest 子进程”场景。
- 建议：增加使用临时 session 文件的集成测试：调用 `add_run_process/remove_run_process` 后断言 `active_runs` 的 processes；调用 `heartbeat_run` 后断言 `heartbeat_at` 与 `last_activity` 前进；用伪造 Popen 或真实短命子进程验证 `child` 的 `on_spawn/on_exit` 回调实际触发。至少把 `test_wrapper_exit_with_live_pytest_child_keeps_session` 改为先走生产登记路径再断言 reaper 决策。

### t0112_test_f0002 - AC-0003 的遗留资源“明确诊断”只测了下线隔离，没有测诊断输出

- 严重度：important
- 锚点：AC-0003（“无法确认归属的遗留 `kkmail_test` 资源拒绝回收并输出明确诊断”）
- 位置：`tests/scripts/test_test_pg_session.py:18-29`、`scripts/test_pg_runtime.py:342-353`
- 问题：`test_legacy_project_is_reported_and_never_reclaimed` 把 `legacy_resources` 替身为固定列表，然后只断言 `docker compose ... down` 没有带 `kkmail_test` project；它既没有捕获 `_legacy_diagnostic()` 的日志，也没有断言 `session_status()["legacy"]` 包含诊断文本。把 `close_session` 中的 `_legacy_diagnostic()` 调用删除，或让 `_legacy_diagnostic` 总是返回空列表，这个测试仍然通过。`legacy_resources()` 的 docker filter 本身也没有被任何测试触达（只在其他测试中被 monkeypatch 掉），因此 AC-0003 的“输出明确诊断”与“识别遗留资源”行为均无有效验证。
- 建议：在该测试中断言 `runtime.session_status()["legacy"]` 包含陈旧 project 数量/诊断，或使用 `caplog` 断言 `refusing to reclaim unowned legacy` 警告；另用 fake docker 捕获 `ps -a --filter label=com.docker.compose.project=kkmail_test` 的 argv，验证 `legacy_resources` 的识别路径。

### t0112_test_f0003 - AC-0004 的 degraded 可观测性使用弱断言且未断言 degraded 字段

- 严重度：important
- 锚点：AC-0004（“降级状态可观测”）
- 位置：`tests/scripts/test_test_pg_session.py:97-108`
- 问题：该测试名为 `test_session_status_observes_ports_and_degraded_runs`，但对一个 PID 已死亡、heartbeat 新鲜的 run 只断言 `status["run_states"][run_id] in ("stale", "unknown", "grace")`，没有断言 `status["degraded"]`。实现把 `degraded` 作为独立字段输出（`scripts/test_pg_runtime.py:376-378`），如果它被删除、始终为空，或把该状态误判为可回收的 `stale`，测试仍会通过；这正是“降级状态可观测”没有证据的情况。该断言同时把 `grace`（应保留）和 `stale`（已可回收）混在一个集合里，掩盖了两者语义差异。
- 建议：对当前输入断言精确的 `grace`（或预期的 `unknown`，取决于可核验性），并断言 `status["degraded"]` 包含该 run 及状态文本；如果是为了规避 PID 复用/环境差异，应分别构造确定性的 identity 替身，而不是放宽到三个状态之一。

### t0112_test_f0004 - legacy 测试未隔离真实 `.scratch/test_runs`

- 严重度：minor
- 锚点：测试可信（测试隔离）
- 位置：`tests/scripts/test_test_pg_session.py:34-45`、`tests/scripts/test_test_pg_session.py:18-29`
- 问题：`_isolated_session` 替换了 `SESSION_DIR/SESSION_FILE/SESSION_LOCK/REAPER_LOG`，但没有替换 `RUNS`；`test_legacy_project_is_reported_and_never_reclaimed` 调用 `close_session` 后，`_clean_registered_runs` 会遍历真实 `.scratch/test_runs`。当前工作区所有记录合法所以通过；但在带有旧 t083 记录（缺少 `project` 字段）或残留非法 run 目录的工作区，`load_record` 会抛 `SafetyError`，该测试直接失败。测试结果取决于实现工作区的运行残留，不是 hermetic。
- 建议：在 `_isolated_session` 中把 `runtime.RUNS` 指向 `tmp_path / "runs"` 并创建空目录，或在 `test_legacy...` 内显式 monkeypatch `RUNS`。

### t0112_test_f0005 - run 管线重构后 ensure_session/touch_session 覆盖未补回

- 严重度：minor
- 锚点：refactor 覆盖（旧测试删除后的等价覆盖）
- 位置：`tests/scripts/test_test_pg_runtime.py:263-267`（替代测试）；被删除的 `test_run_registers_and_touches_session`
- 问题：旧 `test_run_registers_and_touches_session` 断言 `run()` 调用 `ensure_session` 并更新 session（`touch_session`）；重构为 `runner.run()` 后，新 `test_run_reserves_ownership_before_database_allocation` 只断言 `begin/heartbeat-start/create/cleanup/unregister`，`ensure_session` 和 `touch_session` 都在 `_stub_run_pipeline` 中被替换且没有事件断言。若 `run()` 删掉 `ensure_session()` 或 `touch_session()`，该测试仍通过，属于重构造成的覆盖回退。
- 建议：在 `_stub_run_pipeline` 中为 `ensure_session` 与 `touch_session` 追加事件，并在 `test_run_reserves_ownership_before_database_allocation` 断言它们发生；或保留一个独立的 run 编排测试。

## 结论

- 前轮 finding 复核：首轮，无前轮 finding。
- 改测方向复核：未发现为迁就实现而反转/弱化既有预期；旧固定 project/2 小时年龄语义改写由 t112 规格驱动，但 run 的 ensure/touch 覆盖未补回（见 f005）。
- 本轮新发现：5 条（important 3，minor 2）。
- 未进表的提示：`tests/scripts/test_pin_base_images_bootstrap.py:131,153` 的 `skipif` 依赖 `/var/run/docker.sock`；已调查，脚本本身硬性检查该 socket，属于环境前提而非以跳过掩盖失败，无 Docker 主机上 AC-0005 的自动覆盖会缺席。`test_test_pg_runtime.py:135` 与 `test_medium_providers_sync_blobs.py` 的脚本文本断言是结构证据，行为覆盖由 `test_start_mail_core_imap.py` 与实例/端口测试承担。
- 总体判断：存在未解决 important finding 与 AC-0002/003/004 的 TICK-VOID，测试证据不足以支撑打勾，task 尚不可信。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。结构测试覆盖 canonical root 派生 project、动态端口 inspect 与跨 project 拒绝；真实双 worktree 的 session-end/reaper 并发行为来自实施笔记，未独立重跑两个 worktree。
- AC-0002：TICK-VOID，re_verified。长跑不按年龄回收、PID 复用/死亡与 heartbeat grace 有单测，但子进程登记与 heartbeat 持久化被替身/伪造状态绕过，见 f001。
- AC-0003：TICK-VOID，re_verified。死 PID 回收与 legacy 不下线有测试，但“明确诊断”和 legacy 资源识别路径无断言，见 f002。
- AC-0004：TICK-VOID，re_verified。会话锁、活跃 run 拒绝与显式 cleanup 有测试，但降级状态只用 `stale|unknown|grace` 弱断言且未断言 `degraded`，见 f003。
- AC-0005：TICK-VALID，re_verified。`tests/scripts/test_pin_base_images_bootstrap.py:140` 的 6 组 host/daemon 参数化捕获真实 skopeo argv，覆盖 `x86_64|amd64→amd64`、`aarch64|arm64→arm64`，本次重跑通过。
- AC-0006：TICK-VALID，re_verified。`docs/blueprint/testing.md:98` 已列翻译 API/服务 full PG 门禁；`.scratch/test_runs/d3cf0a3a9f7a45b6b973421f5912a4a6/junit.xml` 解析出 2530 个 testcase、38 个 translation 用例、0 failure。
- AC-0007：TICK-VALID，trust_prior。本次独立重跑 `pytest tests/scripts -q` 得 257 passed / 43 skipped；全量 PG/frontend/desktop 门禁依赖实施笔记与 JUnit 取证，未独立重跑全部命令。

coverage = 2/7

verdict: FAIL

## Round 2 (2026-12-01T03:30:32+08:00)

reviewed_scope: bd096411241aeadf

### Findings

本轮无新增 finding。

### 结论

- 前轮 finding 复核（以当前 `git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8` 完整 worktree 为准）：
    - `t0112_test_f0001`：修不彻底，仍为 important。`tests/scripts/test_test_pg_session.py:284` 已用真实 `begin_run`/`add_run_process`/`remove_run_process`/`heartbeat_run` 读回 session，持久化缺口已补；但：① `tests/scripts/test_test_pg_ownership.py:90-106` 的 heartbeat 线程测试仍只断言 `len(calls) >= 1`，线程只更新一次即退出仍通过，AC-0002「执行期间 heartbeat 持续更新」仍无有效证据；② `run()` 把 `on_spawn/on_exit` 接到 `child()` 的链路没有断言——`tests/scripts/test_test_pg_runtime.py:232` 的 fake_child 忽略 kwargs，`tests/scripts/test_test_pg_session.py:264` 的 wrapper 测试只在当前时刻断言 `reaper_should_close` 为 False，即使子进程身份未计入，fresh heartbeat 的 `grace` 也会阻断回收，无法区分「子进程身份生效」与「heartbeat grace 生效」；progress.md 声称的「child 回调覆盖」在 diff 中不存在。
    - `t0112_test_f0002`：已消除。`tests/scripts/test_test_pg_session.py:27-60` 断言 `session_status()["legacy"]` 文本、warning、`legacy_resources` 的 docker filter argv 及无 session CLI 诊断，且 close 路径不向旧 project 下发 `docker compose -p`。
    - `t0112_test_f0003`：已消除。`tests/scripts/test_test_pg_session.py:131-144` 对 degraded run 精确断言 `run_states == "unknown"` 与 `degraded == ["run ...: unknown"]`；真实 `grace`/`stale`/`unknown` 计算由 `tests/scripts/test_test_pg_ownership.py:43-87` 覆盖。
    - `t0112_test_f0004`：已消除。`tests/scripts/test_test_pg_session.py:65-79` 的 `_isolated_session` 已将 `RUNS` 指向 `tmp_path/runs`。
    - `t0112_test_f0005`：已消除。`tests/scripts/test_test_pg_runtime.py:263-267` 断言 `ensure`/`begin`/`heartbeat-start`/`create` 与 `cleanup`/`unregister`/`touch` 事件，`run()` 删除 ensure/touch 会失败。
- 改测方向复核：无「迁就实现」的改测。`tests/mail_core/test_medium_providers_sync_blobs.py` 与 `tests/scripts/test_start_mail_core_imap.py` 的断言变更是动态 project/端口规格驱动；被删除的旧 session 测试均有等价或更强的新测试（旧 `test_run_registers_and_touches_session`、`test_reaper_keeps_session_while_a_test_run_is_active` 分别由 `test_run_reserves_ownership_before_database_allocation` 与长跑/dead-pid 测试替代）。
- 本轮新发现：0 条。
- 未进表的提示：`tests/scripts/test_test_pg_session.py:139` 用 monkeypatch 替换内部 `run_activity` 注入 `unknown`，真实 liveness 计算已由 ownership 测试覆盖，故不单独出 finding；`tests/scripts/test_full_stack_e2e_port_retry.py:158` 只断言 `len(registered) >= 2`，未断言 remove/unregister，属可选覆盖扩展；`run()` 的 `begin_run` 返回 None 后的重试循环无专门测试（`_stub_run_pipeline` 的 begin_run 恒成功），属可选扩展。`tests/scripts/test_pin_base_images_bootstrap.py:130,152` 的 docker socket `skipif` 已调查，是脚本硬性环境前提，非以跳过掩盖失败。
- 总体判断：Round 1 的 f001 修不彻底，AC-0002 仍为 TICK-VOID；测试证据不足以支撑该 AC 打勾，task 尚不可信。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。结构测试 `test_compose_project_is_stable_and_scoped_to_canonical_root`、`test_instances_read_dynamic_ports_from_container_inspect`、`test_instance_rejects_container_from_another_worktree`、`test_close_session_cleans_runs_before_removing_containers` 本轮复跑通过；真实双 worktree 的 session-end/reaper 并发行为依赖 progress.md 记录，未独立重跑两个 worktree。
- AC-0002：TICK-VOID，re_verified。长跑（10 小时仍在世）不回收、PID 复用/身份不可核验、grace→stale 有单测，真实 add/remove/heartbeat 持久化已测；但 heartbeat 线程周期性与 `run()`→`child()` 回调接线仍无有效断言，见 f001 剩余部分。
- AC-0003：TICK-VALID，re_verified。`test_dead_pid_does_not_block_idle_reclaim`、`test_legacy_project_is_reported_and_never_reclaimed`、`test_legacy_resources_queries_retired_project`、`test_session_status_without_session_reports_legacy` 本轮复跑通过。
- AC-0004：TICK-VALID，re_verified。`test_begin_run_reserves_inside_the_session_and_detects_replacement`、`test_explicit_close_refuses_while_a_run_is_active`、`test_explicit_cleanup_refuses_active_run_and_removes_stale_registry`、`test_ensure_session_refuses_to_replace_session_with_active_run` 及精确 `degraded` 断言本轮复跑通过。
- AC-0005：TICK-VALID，re_verified。`tests/scripts/test_pin_base_images_bootstrap.py:132-152` 的 6 组 host/daemon 参数化捕获真实 skopeo argv；本机构件选择由 fixture 仅提供宿主架构二进制间接验证；本轮复跑通过。
- AC-0006：TICK-VALID，re_verified。`docs/blueprint/testing.md:98` 已列翻译 API/服务 full PG 门禁；解析 `.scratch/test_runs/8c7e0ee71ffd4df19424fcc908b74b37/junit.xml` 得 2535 个 testcase、38 个 translation 用例、0 failure。
- AC-0007：TICK-VALID，trust_prior。本轮独立重跑 `pytest tests/scripts` 得 262 passed / 43 skipped；全量 PG、frontend、desktop 与 E2E 门禁来自 progress.md 与 JUnit 取证，未逐条独立重跑。

coverage = 6/7

verdict: FAIL

## Round 3 (2026-12-01T03:51:35+08:00)

reviewed_scope: 4460b5ed4f0e6eab

### Findings

本轮无新增 finding。

### 结论

- 前轮 finding 复核（以当前 `git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8` 完整 worktree 为准）：
    - `t0112_test_f0001`：已消除。① `tests/scripts/test_test_pg_ownership.py:90-108` 的 heartbeat 测试现在要求 update 至少 3 次（第三次返回 False），`done.wait(2)` 与 `len(calls) >= 3` 使「只更新一次」的实现失败；② `tests/scripts/test_test_pg_runtime.py:234-241` 的 fake_child 已消费 `on_spawn/on_exit`，`tests/scripts/test_test_pg_runtime.py:270-276` 断言 migrate 与 pytest 两次子进程的 add/remove；③ `tests/scripts/test_test_pg_session.py:264-289` 在断言前把 wrapper 身份替换为死 PID，并把 heartbeat/`last_activity` 置为 10 小时前，`reaper_should_close` 为 False 只能由真实存活的 pytest 子进程解释；`tests/scripts/test_test_pg_session.py:292-314` 另断言 begin/add/remove/heartbeat 的持久化。本轮定向重跑 `pytest tests/scripts/test_test_pg_ownership.py tests/scripts/test_test_pg_session.py tests/scripts/test_test_pg_runtime.py tests/scripts/test_pin_base_images_bootstrap.py` 得 73 passed。
    - `t0112_test_f0002`：仍已消除。`tests/scripts/test_test_pg_session.py:27-60` 断言 `session_status()["legacy"]` 文本、warning、`legacy_resources` 的 docker filter argv 及无 session CLI 诊断，且 close 不向旧 project 下发 `-p`。
    - `t0112_test_f0003`：仍已消除。`tests/scripts/test_test_pg_session.py:131-144` 对 degraded run 精确断言 `run_states == "unknown"` 与 `degraded == ["run ...: unknown"]`。
    - `t0112_test_f0004`：仍已消除。`tests/scripts/test_test_pg_session.py:65-79` 的 `_isolated_session` 已将 `RUNS` 指向 `tmp_path/runs`。
    - `t0112_test_f0005`：仍已消除。`tests/scripts/test_test_pg_runtime.py:209-218,270-276` 断言 `ensure`/`begin`/`heartbeat-start`/`create` 及 `cleanup`/`unregister`/`touch` 事件。
- 改测方向复核：无「迁就实现」的改测。本轮相对 Round 2 的测试改动只补齐 heartbeat 周期性与 child 回调/子进程身份覆盖，未反转或弱化既有预期。
- 本轮新发现：0 条。
- 未进表的提示：`tests/scripts/test_test_pg_runtime.py:221-231` 的 FakeHeartbeat 只记录构造事件，未断言 `run()` 调用 `heartbeat.start()` 或 update 参数确为 `runtime.heartbeat_run`（生产接线见 `scripts/test_pg_run.py:111-112`），属可选覆盖扩展；`tests/scripts/test_test_pg_runtime.py:203-248` 的 `begin_run` stub 恒成功，`run()` 在 session 变更后的重试循环无专门测试；`tests/scripts/test_full_stack_e2e_port_retry.py:161` 只断言 `len(registered) >= 2`，未断言 remove/unregister；`tests/scripts/test_pin_base_images_bootstrap.py:131,153` 的 docker socket `skipif` 已调查，是脚本硬性环境前提，非以跳过掩盖失败。
- 总体判断：Round 2 的 f001 已消除，全部 AC 打勾有真实测试或实施记录证据支撑，无未解决 blocking finding。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。结构测试 `test_compose_project_is_stable_and_scoped_to_canonical_root`、`test_instances_read_dynamic_ports_from_container_inspect`、`test_instance_rejects_container_from_another_worktree`、`test_close_session_cleans_runs_before_removing_containers` 本轮复跑通过；真实双 worktree 的 session-end/reaper 并发行为依赖 progress.md 记录的临时 peer worktree 命令与 222 次查询/0 失败证据，未独立重跑两个 worktree。
- AC-0002：TICK-VALID，re_verified。10 小时活跃 run 不回收、PID 复用/身份不可核验、grace→stale 有单测；heartbeat 线程要求多周期更新，`run()` 的 child 回调与真实子进程身份保持会话均有断言，`add/remove/heartbeat_run` 持久化本轮定向复跑通过。
- AC-0003：TICK-VALID，re_verified。`test_dead_pid_does_not_block_idle_reclaim`、`test_legacy_project_is_reported_and_never_reclaimed`、`test_legacy_resources_queries_retired_project`、`test_session_status_without_session_reports_legacy` 本轮复跑通过。
- AC-0004：TICK-VALID，re_verified。`test_begin_run_reserves_inside_the_session_and_detects_replacement`、`test_explicit_close_refuses_while_a_run_is_active`、`test_explicit_cleanup_refuses_active_run_and_removes_stale_registry`、`test_ensure_session_refuses_to_replace_session_with_active_run` 及精确 `degraded` 断言本轮复跑通过。
- AC-0005：TICK-VALID，re_verified。`tests/scripts/test_pin_base_images_bootstrap.py:128-152` 的 6 组 host/daemon 参数化捕获真实 skopeo argv，覆盖 `x86_64|amd64→amd64`、`aarch64|arm64→arm64` 与不同架构组合；本机构件选择由 fixture 仅提供宿主架构二进制间接验证；本轮复跑通过。
- AC-0006：TICK-VALID，re_verified。`docs/blueprint/testing.md:98` 已列翻译 API/服务 full PG 门禁；解析 `.scratch/test_runs/8c7e0ee71ffd4df19424fcc908b74b37/junit.xml` 得 2535 个 testcase、38 个 translation 用例、0 failure、2 skipped。
- AC-0007：TICK-VALID，trust_prior。本轮独立重跑 `pytest tests/scripts` 得 262 passed / 43 skipped，`pytest .repo_template/tests -q -m contract` 得 389 passed / 1 skipped，敏感扫描 0 违规；前端/桌面/full PG 全量门禁依赖 progress.md 与 JUnit 取证，未逐条独立重跑。

coverage = 5/7

verdict: PASS
