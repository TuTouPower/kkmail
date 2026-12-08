# Task spec

## 背景

测试 PostgreSQL 服务已改为会话生命周期，但 compose project 固定为 `kkmail_test`，`session.json` 却位于每个 worktree 的 `.scratch` 下。两个 worktree 各自认为拥有同一容器；任一 worktree 执行 `session-end`/reaper 时只清理自己的 runs，随后 `docker compose -p kkmail_test down`，会杀掉另一个 worktree 正在使用的 PG。Compose 的 PG `15433` 与 IMAP `1143` 都绑定固定宿主端口，单改 project 名仍不能双开；共享容器还会让多个 worktree 的 IMAP fixture 状态相互污染。活跃 run 的判定又绑定年龄上限：`fresh_active_runs` 只认 `now - started_at < 7200s` 且 PID 存活的 run，超过 2 小时的合法测试会被视为非 fresh；`last_activity` 只在启动/结束更新，reaper 可清理仍存活的 run 数据库。登记的是包装器 PID，实际 pytest 子进程可能以新会话继续使用 DB；PID 复用、心跳滞后、父进程退出但子进程尚存都可能误判。run 在 `ensure_session` 后创建数据库才 `register_run`，reaper/`session-end` 有空档可关服务；`ensure_session` 的 stale 分支也会直接 down，显式 `cleanup` 是另一销毁入口。

部署引导同样存在架构字符串分裂：`pin_base_images.sh` 对宿主 arch 做了 `x86_64→amd64` 映射，但 daemon 的 `target_arch` 只映射 `aarch64→arm64`；amd64 Linux 上 `docker info` 返回 `x86_64`，skopeo 以 `--override-arch x86_64` 找不到 OCI `amd64` 镜像，首个基础镜像导入即失败。arm64 开发机掩盖该问题。t105 改路由签名后 t103 翻译 API 测试失效，也暴露出翻译用例未进入文档化门禁矩阵。

根因是测试 PG 的“所有权/活跃”没有全局权威，并发资源分配与回收没有互斥，部署 arch 规范化没有单一 helper，门禁矩阵没有覆盖翻译链路。按开发铁律，把测试 PG 变成有全局所有权、心跳与安全回收边界的资源，删除年龄猜测；架构字符串由同一规范化函数生成。

## 契约区

### 范围

- 测试 PG 隔离：选择“每 worktree 独立 compose project + 独立 PG/IMAP 容器 + OS 动态宿主端口”。project 名由 canonical root 派生，PG/IMAP 端口以 `127.0.0.1::<container>` 动态分配并从容器 inspect 读取，写入该 worktree 的 session 并向测试进程/E2E 传播；关闭/回收只操作本 worktree 的资源，跨 worktree 不再共享容器。
- 会话所有权：覆盖资源分配、`register_run`、显式 cleanup、stale 处理、降级状态；关闭/回收前必须证明没有其他活跃 run；无法确认归属的遗留 `kkmail_test` 资源拒绝回收并报告。
- 活跃判定：以 run 的真实子进程身份 + 运行期 heartbeat 为权威，删除“超过 2 小时即非活跃”的年龄上限；定义心跳周期、允许延迟、包装器 PID 与 pytest 子进程的关系、PID 复用防护、核验失败时的保留/回收规则；测试执行期间持续更新 `last_activity`。
- 并发竞态：A 正在 `ensure_session`/创建数据库/注册时，B 执行关闭或 stale 清理不得拆掉 A；分配与注册必须在同一所有权临界区或可证明安全的两阶段协议内。
- 部署引导：`pin_base_images.sh` 的宿主 arch 与 daemon arch 共用同一映射 helper，支持 `x86_64|amd64→amd64`、`aarch64|arm64→arm64`；测试捕获实际 argv，而不是只断言脚本文本。
- 门禁矩阵：把翻译 API/服务用例纳入 `docs/blueprint/testing.md` 的 full PG 门禁说明，与 t110 修复后的测试协同；用 JUnit 证明选定用例实际运行并通过。

### 非范围

- 测试数据库 schema 隔离算法与迁移执行器。
- 生产部署的 registry/代理拓扑。
- 翻译功能本身的实现（t110）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：两个 worktree 同时运行测试时各自使用独立 compose project、独立 PG/IMAP 容器与动态宿主端口，互不使用对方端口或 fixture 状态；worktree A 分别通过 `session-end` 与 reaper 两条关闭路径触发后，worktree B 的持续查询与测试仍完成，不出现连接中断。
- [x] AC-0002：运行超过 2 小时的活跃测试 run 不会被 reaper 关闭；执行期间 heartbeat 持续更新，包装器退出但 pytest 子进程仍使用 DB 时按子进程身份保持会话；PID 存活但心跳滞后、PID 复用、核验失败分别按定义的保留/回收规则处置。
- [x] AC-0003：PID 已死亡且无子进程使用 DB 的陈旧 run 会被清理；无法确认归属的遗留 `kkmail_test` 资源拒绝回收并输出明确诊断；不因取消年龄上限而永久占用会话。
- [x] AC-0004：资源分配、注册、显式 cleanup、stale 处理共享同一所有权/互斥约束；A 正在分配或注册时 B 执行关闭不会拆掉 A；关闭/回收前后均可证明没有其他活跃 run；降级状态可观测。
- [x] AC-0005：`pin_base_images.sh` 通过命令替身捕获真实 skopeo argv：宿主 `x86_64` 与 daemon `x86_64` 映射为 OCI `amd64`，`aarch64`/`arm64` 映射为 `arm64`，宿主与 daemon 不同架构的组合也使用正确参数；本机构件选择仍按宿主 arch。
- [x] AC-0006：`docs/blueprint/testing.md` 明确列出翻译 API/服务用例属于 full PG 门禁；t110 修复后的 `test_translation_api.py` 在 full PG 门禁中实际执行并通过，JUnit 结果证明选定用例被收集并运行，而不是只在矩阵中声明。
- [x] AC-0007：测试工具相关单测、脚本静态检查与项目门禁全量通过；门禁命令与取证口径按 `docs/blueprint/testing.md` 与本 task 测试策略执行。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001/AC-0002/AC-0004 的真实双 worktree 并发用临时 worktree + 两个真实测试进程验证；独立 project/动态端口作为结构证据，真实两进程命令与运行中查询作为行为证据，并在实施笔记记录命令与输出。
- 其余 AC 全部可自动测试。

## 上下文区

- 关联 spec：docs/specs/testing_quality.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已核对 `test_pg_runtime.py:30-33,258-278,334-345,418-419` 与 `pin_base_images.sh:39-44,92-102`；本机为 arm64，未能实测 amd64 导入。Codex 审阅 112-01..112-04 已纳入本规格（见 progress.md）。

### 有意不测

- 真实多主机 CI 并发：用本机多 worktree 与两个测试进程模拟，不引入 CI 供应商。
- 真实 registry 拉取：沿用 p082 的固定 skopeo 与本地 daemon 导入路径；只验证 argv 与本地参数。

### 测试策略

- 门禁口径：后端 full PG 用 `scripts/run-mail-core-tests.sh run`；模板/前端/桌面/敏感扫描用 `docs/blueprint/testing.md` 的 `test_cmd`；黑盒用 `blackbox_verify`。未执行项必须在 `progress.md` 记录命令、跳过原因与替代证据。
- 扩展 `tests/scripts/test_test_pg_runtime.py`：跨 worktree 所有权、心跳/子进程身份、长跑不回收、PID 复用/死亡、分配/注册/cleanup/stale 竞态、未知归属拒绝。
- 扩展 `tests/scripts/test_pin_base_images_bootstrap.py`：捕获真实 argv，host/daemon 架构参数化。
- 运行真实双 worktree 并发命令并记录到实施笔记；检查 JUnit 证明翻译用例运行。
- 全量门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。compose 端口、进程身份与 skopeo arch 参数均为已核实内部/工具契约。

### 风险与回退

- 风险：每 worktree 独立容器会增加容器数量与镜像构建次数；动态端口分配需同步 PG/IMAP/E2E 配置；heartbeat 线程可能影响测试退出；旧全局 `kkmail_test` 资源需人工确认归属。
- 回退：撤回实现 commit；恢复共享 compose project 与年龄上限；在文档中明确单 worktree 限制并禁止并发。

### 依赖与约束

- 依赖 t083 的会话生命周期与 p082 的 pinned skopeo 引导；依赖 t110（翻译 API 测试修复与门禁矩阵协作）。
- 约束：不得破坏共享 PG 的 loopback 绑定与专用密码；reaper 清理前必须 fail-closed 证明无活跃 run；无法确认归属时拒绝销毁。

### Finalization 时更新的 blueprint

- `docs/specs/testing_quality.md`：测试 PG 所有权、心跳、端口与回收规则。
- `docs/blueprint/testing.md`：翻译用例门禁矩阵、JUnit 取证与并发测试说明。
- `docs/blueprint/decisions/YYYYMMDD_test_session_ownership.md`：全局会话所有权与回收边界决策。
