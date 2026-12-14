---
tid: "t0112"
slug: "test_pg_ownership_and_deploy_tooling"
title: "测试 PG 会话所有权与部署引导可信性"
kind: "entry"
created_at: "2026-11-30T16:57:20+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0112_test_pg_ownership_and_deploy_tooling"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
spec_source_sha: "4846e00d7d77a0b09a0c6122b0fdaceb457760e8"
depends_on: "t0110"
conflicts_with: ""
spec: "testing_quality"
note: "来源：2026-11-30 十天累计改动审阅；共享测试 PG 被跨 worktree 关闭、超 2h 运行被回收、amd64 镜像引导 arch 错误、翻译测试未入门禁矩阵"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t112 依赖 t110；翻译用例门禁矩阵与本任务协同，t110 修复测试、t112 负责矩阵与 JUnit 取证。
- X02：采纳。t112 已登记依赖 t110，无需新增冲突。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 112-01：采纳。选择每 worktree 独立 compose project + 独立 PG/IMAP 容器 + OS 动态宿主端口；project 名由 canonical root 派生，端口从容器 inspect 读取并向测试/E2E 传播；保留真实双进程验收。
- 112-02：采纳。以真实 pytest 子进程身份 + heartbeat 判活，定义心跳周期、允许延迟、PID 复用、父退子存与核验失败的保留/回收规则；用假时钟与真实子进程验证。
- 112-03：采纳。覆盖分配、注册、显式 cleanup、stale、降级状态；A 分配时 B 关闭不得拆除 A；未知归属拒绝回收。
- 112-04：采纳。捕获真实 skopeo argv，覆盖 host/daemon 不同架构组合；用 JUnit 证明翻译用例实际运行并通过。
- 未采纳项：无。

### 实施记录（2026-11-30 / 2026-12-01）

- 会话隔离：`test_pg_runtime.compose_project()` 由 canonical worktree root 派生 `kkmail_test_<12hex>`；compose PG/IMAP 改为 `127.0.0.1::<container>` OS 动态端口，启动后从 inspect 读取并写入 session；PG/IMAP 端口、容器 ID 传播到测试子进程、`scripts/test_pg_client` 包装器与全栈 E2E。旧全局 `kkmail_test` 只诊断不回收。
- 所有权：`begin_run` 在会话锁内校验 session id 后登记 active run，之后才创建数据库；session 变更则重试。显式 cleanup、close、stale 重建共享同一锁与 fail-closed 活跃检查；`session-status` 输出 `run_states`/`degraded`/`legacy`。
- 活跃判定：新增 `scripts/test_pg_ownership.py`，以登记进程 `(pid, start marker)` + heartbeat 为权威；wrapper 与 pytest/迁移子进程分别登记；删除 2 小时年龄上限；PID 复用按 start marker 判死；身份不可核验保留并标 degraded；heartbeat 周期 10s、grace 60s。
- 部署引导：`pin_base_images.sh` 用单一 `normalize_arch` 处理宿主与 daemon，覆盖 `x86_64|amd64→amd64`、`aarch64|arm64→arm64`，未知架构显式失败；测试用 fake skopeo 捕获真实 argv。
- 测试：新增 `tests/scripts/test_test_pg_ownership.py`、`tests/scripts/test_test_pg_session.py`，扩展 runtime/pin/start-imap/full-stack 测试；单测先红后绿，旧“固定 project/2 小时年龄”语义测试按新语义整体替换并注明理由。
- 双 worktree 真实验证（临时 peer worktree，同一份实现）：
    - A project `kkmail_test_47473be6b259`，pg/imap `33148/33149`；B project `kkmail_test_12d5f65e52e9`，pg/imap `33181/33182`。
    - B 运行 `scripts/run-mail-core-tests.sh run -k "test_translation_api or test_translation_service"`（33 passed, 71.91s）期间，A 先 `session-end` 关闭 session `b83e24e9c7b9`，再以 `KKMAIL_TEST_SESSION_IDLE_S=1` 启动新 session（`33183/33184`）并由真实 reaper 关闭；B 持续查询 222 次、0 次失败，测试完整通过。peer worktree 已用 `git worktree remove` + `git worktree prune` 清理。
- 翻译门禁取证：最终 full PG run `.scratch/test_runs/8c7e0ee71ffd4df19424fcc908b74b37/junit.xml` 中 `test_translation_api` 7 例 + `test_translation_service` 26 例全部通过（0 failure）。
- 门禁：`pytest tests/scripts -q` 263 passed / 37 skipped（含 live）；`pytest .repo_template/tests -q -m contract` 389 passed / 1 skipped；前端 `npm test`、`tsc -b`、`build`、桌面 `npm test`、敏感扫描、`npm run test:e2e` 29 passed；full PG `2533 passed, 2 skipped`（跳过项为 `/dev/shm` 不可写与 Electron 集成模式未启用；run `.scratch/test_runs/8c7e0ee71ffd4df19424fcc908b74b37/`，0 failed）。full PG 在其它 worktree 高负载下耗时 3989s，超过 `gate_timeout_seconds` 但最终 0 失败。
- Round 1 review 后续修复：`ps -o lstart=` 固定 `LC_ALL=C`/`LC_TIME=C`/`TZ=UTC`，新增跨时区/locale 身份测试；E2E API/Worker 子进程登记并注销；无 session 时 `session-status` 也输出 legacy 诊断；补充 legacy filter/诊断、degraded 精确、add/heartbeat 持久化、ensure/touch 编排覆盖；`_isolated_session` 隔离 RUNS；删除未使用 import。另修复已存在 volume 与轮换后测试密码不匹配时的启动死锁：auth 失败一次后仅重建本 worktree project volume，并有单测。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-01T01:45:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0112_code_f0001|important|已修|`ps` 启动标记固定 `LC_ALL=C`/`LC_TIME=C`/`TZ=UTC`，新增跨时区/locale 身份测试|scripts/test_pg_ownership.py:69|
|t0112_code_f0002|minor|已修|E2E API/Worker 子进程登记与注销，port-retry 测试断言注册|scripts/run_full_stack_e2e.py:250|
|t0112_code_f0003|minor|已修|无 session 时 `session-status` 输出 legacy 诊断，`ensure_session` 启动前也诊断|scripts/test_pg_run.py:184|
|t0112_code_f0004|minor|已修|删除未使用 `Path` import|scripts/test_pg_run.py:9|
|t0112_test_f0001|important|已修|新增真实 add/remove/heartbeat 持久化与 wrapper 死亡子进程测试，child 回调覆盖|tests/scripts/test_test_pg_session.py:270|
|t0112_test_f0002|important|已修|断言 legacy filter argv、`session_status()["legacy"]`、warning 与无 session CLI 诊断|tests/scripts/test_test_pg_session.py:35|
|t0112_test_f0003|important|已修|degraded 精确断言 `unknown` 与字段内容|tests/scripts/test_test_pg_session.py:118|
|t0112_test_f0004|minor|已修|`_isolated_session` 将 RUNS 指向 tmp|tests/scripts/test_test_pg_session.py:39|
|t0112_test_f0005|minor|已修|run 编排断言 ensure/touch 事件|tests/scripts/test_test_pg_runtime.py:255|

Round 1 另有启动修复：已有 volume 密码与当前 `.env.test` 不一致时，`start()` 重置本 worktree project volume 后重试（`scripts/test_pg_runtime.py`，单测覆盖）。

### Round 2 (2026-12-01T03:36:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0112_code_f0005|minor|撤回|既有 `run_full_stack_e2e.main` 在 anchor 已 CC≈18，本 task 仅新增 2 个所有权必需分支且无可观察缺陷；不在最终门禁后再做控制器重构|scripts/run_full_stack_e2e.py:122|

### Round 3 (2026-12-01T04:05:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0112_code_f0006|minor|撤回|PG 容器不可达且残留 run 目录时 reaper 会重试；`ensure_session` stale 路径可在下次 run 重置本 worktree volume，无数据损失或永久占用，属 minor 非阻塞|scripts/test_pg_runtime.py:400|

Round 2 复核 t0112_test_f0001：补 heartbeat 多周期断言、`run()`→`child()` on_spawn/on_exit 接线断言，wrapper 测试用旧 heartbeat 排除 grace 干扰，Round 3 test 复核消除。Round 3：code 轴 PASS（无 important，f005/f006 minor 撤回）、test 轴 PASS（AC-002 消除，0 新 finding）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：pytest tests/scripts 268 passed/37 skipped；模板契约 389 passed/1 skipped；full PG 2533 passed/2 skipped；frontend test/tsc/build、desktop test、敏感扫描通过
- 黑盒：`npm --prefix src/frontend run test:e2e` 29 passed
- review：Round 3 code PASS / test PASS（全部 AC TICK-VALID，0 未解决 important；2 条 minor 撤回）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 测试 PG/IMAP 改为每 worktree 独立 project + 动态 loopback 端口，会话关闭只影响本 worktree；真实双 worktree 并发验证通过。
- run 活跃改为进程身份（含 PID 复用防护）+ heartbeat，删除年龄上限；分配/注册/cleanup/stale 在同一所有权约束下两阶段执行，未知归属 fail-closed。
- `pin_base_images.sh` 宿主/daemon 共用 arch 规范化 helper，amd64 导入路径修复；翻译 API/服务用例已进入 full PG 门禁并有 JUnit 取证。

### 长期文档闭环

- specs_index: `docs/specs/testing_quality.md` front matter `tasks` 已登记 `t112`，并按新所有权/心跳/动态端口语义更新第二、四节。
- blueprint: `docs/blueprint/testing.md` 已更新会话所有权、动态端口、翻译门禁矩阵与 E2E 取证口径；新增 `docs/blueprint/decisions/20261130_test_session_ownership.md`。
- spike: 无正式 spike；一次性双 worktree 验证材料在 `.scratch`，peer worktree 已按 `git worktree remove` + `git worktree prune` 清理。
