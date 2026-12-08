# Task review t112（reviewer_focus: 代码）

- task：`t112_test_pg_ownership_and_deploy_tooling`
- spec：`docs/tasks/t112_test_pg_ownership_and_deploy_tooling/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：1
- reviewed_at：2026-12-01T01:45:32+08:00

reviewed_scope: 3e7126452d998ac1

## Findings

### t0112_code_f0001 - macOS 进程启动标记随 TZ/locale 渲染，存活 run 可被判 dead 并被关闭

- 严重度：important
- 锚点：AC-0002（PID 复用防护/核验规则）、AC-0004（关闭/回收前必须证明没有其他活跃 run）
- 位置：`scripts/test_pg_ownership.py:69-78`（`_ps_start_marker`）、`scripts/test_pg_ownership.py:98-114`（`identity_state`）
- 问题：非 Linux 路径用 `subprocess.run(["ps", "-o", "lstart=", "-p", pid])` 生成启动标记，未固定 `TZ`/`LC_ALL`/`LC_TIME`；该字符串是本地化渲染结果。标记由 run 包装器在 `begin_run`/`process_identity` 时记录，却在 reaper、`session-end`（`close_session`）或 `explicit_cleanup` 等**其他进程**中重新渲染比对；两者环境不同时，`identity_state` 对同一存活 PID 返回 `dead`，而非 `unknown`/`alive`。实测同一存活 PID：`TZ=UTC` 记录 `Mon Nov 30 17:44:08 2026`，`TZ=Asia/Shanghai` 检查判为 `dead`；`LC_ALL=zh_CN` 下 `ps` 输出同样不同。后果：run 的心跳 grace 60s 过期后被当作 stale，`session-end`/`explicit_cleanup` 不再被 blocking 阻断，可拆掉仍在运行的测试会话；reaper 在包装器被 SIGKILL、pytest 子进程仍使用 DB 且 idle 达到 900s 时也会误回收，正好违反 AC-0002/AC-0004 的保证。仓库现有验证习惯用 `TZ=Asia/Shanghai scripts/run-mail-core-tests.sh run` 前缀（`docs/reviews/review_20261027_021416/validation.md:86`），随后可能在不同 TZ 的 shell 执行 `session-end`，该路径可达。
- 建议：为 `ps` 子进程固定规范化环境（`LC_ALL=C`、`LC_TIME=C`、`TZ=UTC`），或改用与 locale/TZ 无关的进程启动身份；补充跨 `TZ`/`LC_ALL` 的 identity 单测，并断言错配时至少不能落入可回收状态。

### t0112_code_f0002 - E2E 只登记控制器进程，API/Worker 子进程未纳入 run 身份

- 严重度：minor
- 锚点：行为缺陷（AC-0002 的“包装器退出但子进程仍使用 DB 时保持会话”在 E2E 路径不成立）
- 位置：`scripts/run_full_stack_e2e.py:133-144`（登记 E2E run）、`scripts/run_full_stack_e2e.py:230-258`（启动 API/Worker）
- 问题：E2E 仅把控制器本身登记为 run 进程；随后 `Popen` 的 API/Worker 才是实际持有该 PG 连接的进程，从未调用 `add_run_process`。控制器被 SIGKILL（无 finally）后 heartbeat 停止，API/Worker 仍在用 DB；60s grace 后 run 被判 stale，此时 `session-end` 会执行 `docker compose down --volumes`，在 API/Worker 存活时销毁整个 PG 数据卷。pytest 路径登记了子进程，E2E 路径没有同型保护。
- 建议：在 API/Worker `Popen` 后调用 `add_run_process(e2e_run_id, pid)`，退出/`finally` 时 `remove_run_process`；或把 E2E 子进程的登记与清理封装到同一生命周期。

### t0112_code_f0003 - 无 session 时遗留 `kkmail_test` 资源无诊断输出

- 严重度：minor
- 锚点：AC-0003（“无法确认归属的遗留 `kkmail_test` 资源拒绝回收并输出明确诊断”的边缘状态）
- 位置：`scripts/test_pg_runtime.py:356-361`（`session_status` 无 session 直接返回）、`scripts/test_pg_runtime.py:474-533`（`ensure_session` 不检查 legacy）
- 问题：从旧版本升级时旧 `session.json` 缺少 `project` 字段，`load_session()` 返回 `None`；此时 `scripts/run-mail-core-tests.sh session-status`/`session-end` 只输出 “no active test session”，不会报告仍在运行的全局 `kkmail_test` 容器（`_legacy_diagnostic()` 只在新 session 存在时被调用）。拒绝回收本身仍成立，但 AC-0003 要求的“明确诊断”在该可达状态缺失。
- 建议：在 `session_status()`/`ensure_session()` 的无 session 分支也执行并输出 `_legacy_diagnostic()`，或让 `session-status` 在返回 “no active test session” 前附带 legacy 诊断。

### t0112_code_f0004 - 新增 runner 存在未使用的 `Path` 导入

- 严重度：minor
- 锚点：dead code（未使用 import）
- 位置：`scripts/test_pg_run.py:9`
- 问题：`from pathlib import Path` 在该文件中无任何引用，属本 task 新建文件引入的死代码。
- 建议：删除该导入。

## 结论

- 前轮 finding 复核：首轮，无前轮 finding。
- 本轮新发现：4 条（important 1，minor 3）。
- 未进表的提示：
    - 文件过大：`scripts/test_pg_runtime.py` 现 719 物理行（脚本阈值 400），但相对 anchor 净减 22 行，按规则不单独出 finding；`scripts/test_pg_run.py` 238 行、`scripts/test_pg_ownership.py` 189 行、测试文件最大 `tests/scripts/test_test_pg_runtime.py` 364 行，均未达阈值。
    - 圈复杂度：`ensure_session`/`run`/`close_session` 手算近似 CC 均低于 15（未用工具），无 ≥15 函数。
    - 范围外观察：`pg_dump`/`pg_restore` 包装器现在只替换 `127.0.0.1:<动态端口>`，旧实现按字面 `15433` 全局替换，`-p <port>` 或 `localhost:<port>` 形式不再被代理；仓库内现有调用均为 `127.0.0.1` URL，full gate 通过，故未列 finding。
    - 范围外观察：直接运行 `scripts/run_full_stack_e2e.py` 未设置 `KKMAIL_TEST_IMAP_REVISION`，无会话时会使用 `kkmail-test-dovecot:local`，可能复用旧本地镜像；经 `run-mail-core-tests.sh` 的 full gate 路径会设置 revision，故未列 finding。
- 总体判断：会话锁、两阶段注册、动态端口与 legacy 隔离方向正确，但 macOS 启动标记的 TZ/locale 依赖会让存活 run 被误判为 dead 并从关闭/回收路径中移除阻断，AC-0002/AC-0004 不成立；存在未解决 important finding。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。compose project 由 canonical root 派生、动态端口经容器 inspect 写入 session、close/reaper 仅 `down` 本 project；真实双 worktree 并发证据来自实施笔记，未独立重跑。
- AC-0002：TICK-VOID，re_verified。心跳、长跑不按年龄回收、死 PID/grace 规则有实现与单测，但启动标记依赖 TZ/locale（f001），存活进程可被判 `dead`，无法保证按子进程身份保持会话。
- AC-0003：TICK-VALID，re_verified。死 PID stale run 清理、legacy 拒绝回收与 fail-closed 清理均有实现；无 session 时诊断缺失见 f003（边缘状态，不影响拒绝回收的安全性）。
- AC-0004：TICK-VOID，re_verified。`begin_run` 先登记再建库、cleanup/close/stale 重建共享 session lock 且检查 blocking runs；但身份误判（f001）可使活跃 run 在关闭时不被阻断，无法证明“没有其他活跃 run”。
- AC-0005：TICK-VALID，re_verified。本轮重跑 `tests/scripts/test_pin_base_images_bootstrap.py` 得 11 passed（含 6 组 host/daemon 组合，无 skip），通过 fake skopeo 捕获真实 argv 断言 amd64/arm64 映射。
- AC-0006：TICK-VALID，re_verified。`docs/blueprint/testing.md:98` 已列翻译 API/服务属于 full PG 门禁；解析 `.scratch/test_runs/d3cf0a3a9f7a45b6b973421f5912a4a6/junit.xml` 得 `test_translation_api` 7 例 + `test_translation_service` 26 例，0 failure。
- AC-0007：TICK-VALID，trust_prior。本轮独立重跑 `pytest tests/scripts -q` 得 257 passed / 43 skipped，并重跑 pin/ownership/session 相关套件；full PG 全量依赖实施侧 `test_summary.json`（2528 passed / 2 skipped / 0 failed）与 JUnit 证据，未独立重跑（现有会话容器密码与 `.env.test` 不一致，run 在 allocate 阶段失败）。

coverage = 3/7

verdict: FAIL

## Round 2 (2026-12-01T03:36:14+08:00)

reviewed_scope: bd096411241aeadf

### 前轮 finding 复核

- t0112_code_f0001：已消除。`scripts/test_pg_ownership.py:69-73` 的 `_ps_start_marker` 现以 `{**os.environ, "LC_ALL": "C", "LC_TIME": "C", "TZ": "UTC"}` 固定 `ps` 渲染环境；`tests/scripts/test_test_pg_ownership.py:116` 以真实当前进程跨 `TZ=UTC/Asia/Shanghai`、`LC_ALL=C/zh_CN.UTF-8` 断言 start marker 不变，本轮重跑通过。存活 run 不再因检查方时区/locale 被判 dead。
- t0112_code_f0002：已消除。`scripts/run_full_stack_e2e.py:250`、`:262` 在 API/Worker Popen 后 `add_run_process`，API 重试与 finally 分别于 `:280`、`:331` 注销；控制器死亡时仍由子进程身份保持会话。`tests/scripts/test_full_stack_e2e_port_retry.py` 断言注册数 ≥2，本轮重跑通过。
- t0112_code_f0003：已消除。无 session 时 `scripts/test_pg_run.py:181-190` 输出包含 `legacy` 的诊断 JSON；`scripts/test_pg_runtime.py:511` 在创建新会话前也调用 `legacy_diagnostic()`；`tests/scripts/test_test_pg_session.py:52` 覆盖无 session CLI 诊断，本轮通过。
- t0112_code_f0004：已消除。`scripts/test_pg_run.py` 当前导入（第 5-14 行）不含 `Path`。

### t0112_code_f0005 - run_full_stack_e2e.main 圈复杂度 ≥15 且本 task 继续增加编排分支

- 严重度：minor
- 锚点：代码质量（圈复杂度标准 ≥15）
- 位置：`scripts/run_full_stack_e2e.py:122`（`main`）；本 task 新增分支 `:137-144`（ensure_session/begin_run 重试）、`:250`/`:262`（子进程登记）、`:280`/`:331`（注销）、`:350-351`（心跳/注销）
- 问题：`main` 单函数 230 行，AST 近似 CC≈20（anchor 为 18，本 task 净增 2 个分支）。同一函数承担会话预留、测试库建删、API/Worker 生命周期、Playwright 执行与 teardown；新增所有权登记继续堆在该函数，注册失败/重试/异常清理路径无法独立推理。未观察到该复杂度在本轮直接造成行为缺陷，按标准记 minor。
- 建议：把会话预留（`ensure_session`+`begin_run` 循环+heartbeat 启动）与 finally teardown（子进程注销、心跳停止、库清理）抽成小函数，`main` 只保留顺序编排。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。代码核对 compose project 由 canonical root 派生（`scripts/test_pg_runtime.py:57-59`）、compose `127.0.0.1::` 动态端口经 inspect 读取（`:133-152`）、关闭仅对本 worktree project 执行 `down --volumes`（`:409-427`）；真实双 worktree 的 session-end/reaper 并发行为依赖实施笔记证据，未独立重跑。
- AC-0002：TICK-VALID，re_verified。`scripts/test_pg_ownership.py:101-160` 定义 alive/dead/unknown 与 grace/stale，`begin_run` 登记包装器、`add_run_process` 登记 pytest/迁移子进程、`RunHeartbeat` 每 10s 持久化；本轮重跑 ownership/session/runtime 等 82 个脚本测试通过，含真实子进程与跨时区身份用例。
- AC-0003：TICK-VALID，re_verified。`reaper_should_close` 仅在无 blocking run 且空闲超阈值时回收，死 PID run 记 stale；`legacy_diagnostic` 只报告不回收；本轮重跑含 dead-pid、legacy filter argv、无 session CLI 诊断的会话测试通过。
- AC-0004：TICK-VALID，re_verified。`begin_run` 先登记后建库，`close_session`/`ensure_session`/`explicit_cleanup` 均在 session lock 内以 `blocking_runs` 拒绝活跃或不可核验 run；`session_status` 输出 `run_states`/`degraded`；本轮重跑对应会话测试通过。
- AC-0005：TICK-VALID，re_verified。`normalize_arch` 同时用于宿主与 daemon；本轮重跑 `tests/scripts/test_pin_base_images_bootstrap.py`（6 组 host/daemon 参数化 + unsupported host）通过，断言 fake skopeo 收到的 `--override-arch` 实际 argv。
- AC-0006：TICK-VALID，re_verified。`docs/blueprint/testing.md:98` 已列翻译 API/服务属于 full PG 门禁；解析 `.scratch/test_runs/8c7e0ee71ffd4df19424fcc908b74b37/junit.xml` 得 2535 testcase、0 failure、2 skipped，其中 `test_translation_api` 7 例 + `test_translation_service` 26 例。
- AC-0007：TICK-VALID，trust_prior。本轮独立重跑 `pytest tests/scripts -q` 得 262 passed / 43 skipped，另重跑 t112 相关 82 passed；full PG/frontend/desktop/敏感扫描全量结果依赖实施侧报告与上述 JUnit，未独立重跑全部命令。

coverage = 5/7

### 本轮结论

- 本轮新发现：1 条（minor 1）。
- 未进表的提示：
    - 文件过大：`scripts/test_pg_runtime.py` 739 物理行（手写脚本阈值 400/800），但相对 anchor 净减 2 行，按规则不出 finding；其余改动文件最大 `scripts/run_full_stack_e2e.py` 355 行、`tests/scripts/test_test_pg_session.py` 418 行（测试阈值 600），未达阈值。
    - 圈复杂度：`scripts/test_pg_run.py:165` 的 `main` AST 近似 CC≈16，但它是 argparse 六动作分发器（session-status/unit 之外每支基本一次调用），按“分发函数”排除，未进表；其余函数均 \<15。
    - 范围外观察：`start()` 首次 PG 认证失败时一律按密码轮换处理并 `compose down --volumes` 重建本 worktree 测试卷（`scripts/test_pg_runtime.py:655-667`）；仅在无会话/无活跃 run 时可达且测试卷可丢弃，未列 finding。
    - 范围外观察：`pg_dump`/`pg_restore` 包装器仅重写 `127.0.0.1:<动态端口>`（`scripts/test_pg_client/pg_dump:23`），仓库现有调用均使用 127.0.0.1，未列 finding。
    - 范围外观察：直接执行 `scripts/run_full_stack_e2e.py` 且未设 `KKMAIL_TEST_IMAP_REVISION` 时 compose 使用 `:local` 镜像；经 `run-mail-core-tests.sh` 路径会设置 revision。
- 总体判断：Round 1 唯一 important（f001）已在代码与新增测试中消除，其余 minor 亦修复；当前无未解决 critical/important，仅 1 条复杂度 minor，全部 AC 打勾成立。
- 系统性 follow-up：无。

verdict: PASS

## Round 3 (2026-12-01T03:55:25+08:00)

reviewed_scope: 4460b5ed4f0e6eab

### 前轮 finding 复核

- t0112_code_f0001：仍已消除。`scripts/test_pg_ownership.py:69-73` 的 `_ps_start_marker` 继续以 `LC_ALL=C`/`LC_TIME=C`/`TZ=UTC` 固定 `ps` 渲染环境；`tests/scripts/test_test_pg_ownership.py:116-123` 仍覆盖跨 `TZ`/`LC_ALL` 的进程身份稳定性。本轮重跑该测试通过。
- t0112_code_f0002：仍已消除。`scripts/run_full_stack_e2e.py:250`、`:262` 在 API/Worker `Popen` 后登记子进程，`:280`、`:331` 注销；`tests/scripts/test_full_stack_e2e_port_retry.py:161` 断言至少两个子进程被登记。
- t0112_code_f0003：仍已消除。无 session 时 `scripts/test_pg_run.py:181-190` 输出 legacy 诊断 JSON；`scripts/test_pg_runtime.py:511` 在创建新会话前调用 `legacy_diagnostic()`。
- t0112_code_f0004：仍已消除。`scripts/test_pg_run.py` 导入列表（第 5-14 行）无 `Path`。
- t0112_code_f0005：仍存在，未修复（minor，见下）。`scripts/run_full_stack_e2e.py:122` 的 `main` 仍为 230 行、AST 近似 CC≈20（本轮按分支/短路口径复算 20，≥15）；本 task 新增的所有权预留、子进程登记/注销、heartbeat 启停仍全部堆在该函数内，未抽小函数。

### t0112_code_f0006 - 自有 PG 实例不可达且存在未清理 run 目录时，close/reaper 拒绝回收会话，与 ensure_session 兜底不对称

- 严重度：minor
- 锚点：AC-0003（“不因取消年龄上限而永久占用会话”的回收活性边界）；AC-0004（stale 处理需在同一所有权约束下完成）
- 位置：`scripts/test_pg_runtime.py:384-406`（`_clean_registered_runs` 对 `runs` 内非 cleaned 目录直接 `cleanup()`）、`scripts/test_pg_runtime.py:409-432`（`close_session` 直接传播 `SafetyError`）、对照 `scripts/test_pg_runtime.py:502-510`（`ensure_session` 的不可达兜底）
- 问题：`_clean_registered_runs` 末段对 `state["runs"]` 中仍存在目录且 `state != cleaned` 的 run 调用 `cleanup()` → `verify_instance()` → `instance()`。当本 worktree 的 PG 容器因 Docker/OrbStack 重启或外部 `compose down` 停止（IMAP/PG 容器不在 `compose ps` 中）时，`instance()` 抛 “dedicated test postgres container is not running”，`close_session` 直接抛出，`SESSION_FILE` 不删除、本 project 的 `compose down --volumes` 也不执行。用临时 session 与 monkeypatch docker 返回空复现：`last_activity` 超过 idle、`reaper_should_close` 为 True、无 active_runs，但 `close_session("idle", only_if_idle=True)` 抛 `SafetyError`，session 文件保留；`reaper_loop` 每 15s 记录异常重试，`session-end` 同样失败。恢复只能靠下一次 `run`（`ensure_session` 的 stale 分支捕获 `SafetyError` 后仍会 down 本 project）或人工删 session 文件，导致 reaper 对同一“容器不可达”状态与 `ensure_session` 行为分叉。无活跃 run、容器已不存在，本可安全丢弃本 worktree volume。
- 建议：把 `ensure_session:502-510` 的不可达兜底提炼为共享 helper，在 `close_session` 的 blocking 检查通过后复用（不可达时跳过 DB 清理，直接 `compose down --volumes` 并 unlink session），或让 `_clean_registered_runs` 在 `session_instance_alive` 为 false 时记录 warning 后继续关闭；补一条“PG 容器不可达 + 遗留 run 目录”的 reaper 关闭测试。

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。`compose_project()` 由 canonical root 派生（`scripts/test_pg_runtime.py:57-60`），compose 使用 `127.0.0.1::` 动态端口（`config/test_pg_compose.yaml:12,30`），`_container_port` 从 inspect 读取并校验 loopback（`scripts/test_pg_runtime.py:129-144`），端口写入 session（`:513-532`）并传播给测试与 E2E（`scripts/test_pg_run.py:82-85`、`scripts/run_full_stack_e2e.py:144-145`），关闭只对本 project 执行 `down --volumes`（`:423`）；真实双 worktree 的 session-end/reaper 并发行为依赖 `progress.md:46-48` 记录，未独立重跑两个 worktree。
- AC-0002：TICK-VALID，re_verified。`scripts/test_pg_ownership.py:101-160` 定义 identity/alive/dead/unknown 与 heartbeat grace→stale；`begin_run`/`add_run_process`/`heartbeat_run` 在 `scripts/test_pg_runtime.py:546-613` 持久化包装器与子进程身份并更新 `heartbeat_at`/`last_activity`，`RunHeartbeat` 周期性更新（`scripts/test_pg_ownership.py:163-192`）；本轮重跑 ownership/session/runtime 等 73 个脚本测试通过，含真实子进程登记与跨时区身份用例。
- AC-0003：TICK-VALID，re_verified。`reaper_should_close` 仅在无 blocking run 且空闲超阈值时回收（`scripts/test_pg_runtime.py:317-329`），死 PID 经 grace 转 stale；`legacy_diagnostic` 只报告不回收（`:342-353`）。本轮重跑 dead-pid、legacy filter argv、无 session CLI 诊断等会话测试通过；容器不可达时 close 兜底缺失见 f006（fail-closed 的边缘回收活性问题，不改变已有 stale DB 清理路径）。
- AC-0004：TICK-VALID，re_verified。`begin_run` 在会话锁内校验 session id 后登记（`scripts/test_pg_runtime.py:546-568`），`close_session`/`ensure_session`/`explicit_cleanup` 均以 `blocking_runs` fail-closed（`:409-432`、`:492-511`、`:724-739`），`session_status` 输出 `run_states` 与 `degraded`（`:356-381`）；本轮重跑对应会话测试通过。
- AC-0005：TICK-VALID，re_verified。本轮重跑 `tests/scripts/test_pin_base_images_bootstrap.py` 得 11 passed（6 组 host/daemon 参数化 + unsupported host，无 skip），fake skopeo 捕获 `--override-arch` 实际 argv；`normalize_arch` 同时用于宿主与 daemon（`scripts/pin_base_images.sh:38-48,97-98`）。
- AC-0006：TICK-VALID，re_verified。`docs/blueprint/testing.md:98` 明确翻译 API/服务用例属于 full PG 门禁；解析 `.scratch/test_runs/8c7e0ee71ffd4df19424fcc908b74b37/junit.xml` 得 2535 个 testcase、0 failure/2 skipped，其中 `test_translation_api` 7 例 + `test_translation_service` 26 例。
- AC-0007：TICK-VALID，trust_prior。本轮重跑 `pytest tests/scripts -q` 得 262 passed / 43 skipped；full PG/frontend/desktop/敏感扫描/E2E 全量结果依赖 `progress.md` 与上述 full PG JUnit，未独立重跑全部命令。

coverage = 5/7

### 本轮结论

- 前轮 finding 复核：f001-f004 的修复点在当前 diff 中仍成立；f005 仍存在（minor，未修复）。
- 本轮新发现：1 条（minor 1，f006）。
- 未进表的提示：
    - 文件过大：`scripts/test_pg_runtime.py` 739 物理行（手写脚本阈值 400/800），相对 anchor 净减 2 行，按规则不出 finding；其余改动文件最大 `tests/scripts/test_test_pg_session.py` 426 行（测试阈值 600），未达阈值。
    - 圈复杂度：`scripts/run_full_stack_e2e.py:122` 的 `main` 近似 CC≈20，已在 f005；`scripts/test_pg_run.py:165` 的 `main` 近似 CC≈16，但为 argparse 六动作分发器（各支基本一次调用），按分发函数排除；其余函数均 \<15。
    - 范围外观察：`docs/guides/deployment.md:36` 称“文件里的 `imap` 服务”为测试 Dovecot 夹具，但 `docker-compose.mail-core.yml`/`docker-compose.embedded.yml` 均无 imap 服务（夹具实际在 `config/test_pg_compose.yaml`）；该措辞本轮只更新了端口描述，属既有表述问题，未列 finding。
    - 范围外观察：`scripts/start-mail-core-imap.sh:7` 的 pymap 回退仍默认 `1143`；会话/门禁路径使用动态端口，手工回退不参与 AC-0001 的双 worktree 隔离。
    - 范围外观察：直接执行 `scripts/run_full_stack_e2e.py` 且未设 `KKMAIL_TEST_IMAP_REVISION` 时 compose 使用 `:local` 镜像；经 `run-mail-core-tests.sh` 路径会设置 revision。
- 总体判断：当前 diff 中 f001-f004 的修复点仍成立，f005 仍在；本轮仅新增 1 条 fail-closed 边缘回收 minor，无未解决 critical/important，全部 AC 打勾成立。
- 系统性 follow-up：无。

verdict: PASS
