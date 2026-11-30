# Task spec

## 背景

测试 PostgreSQL 服务已改为会话生命周期，但 compose project 固定为 `kkmail_test`，`session.json` 却位于每个 worktree 的 `.scratch` 下。两个 worktree 各自认为拥有同一容器；任一 worktree 执行 `session-end`/reaper 时只清理自己的 runs，随后 `docker compose -p kkmail_test down`，会杀掉另一个 worktree 正在使用的 PG。活跃 run 的判定又绑定年龄上限：`fresh_active_runs` 只认 `now - started_at < 7200s` 且 PID 存活的 run，超过 2 小时的合法测试会被视为非 fresh；`last_activity` 只在启动/结束更新，reaper 可清理仍存活的 run 数据库。

部署引导同样存在架构字符串分裂：`pin_base_images.sh` 对宿主 arch 做了 `x86_64→amd64` 映射，但 daemon 的 `target_arch` 只映射 `aarch64→arm64`；amd64 Linux 上 `docker info` 返回 `x86_64`，skopeo 以 `--override-arch x86_64` 找不到 OCI `amd64` 镜像，首个基础镜像导入即失败。arm64 开发机掩盖该问题。t105 改路由签名后 t103 翻译 API 测试失效，也暴露出翻译用例未进入文档化门禁矩阵。

根因是测试 PG 的“所有权/活跃”没有全局权威，部署 arch 规范化没有单一 helper，门禁矩阵没有覆盖翻译链路。按开发铁律，把测试 PG 变成有全局所有权与心跳的资源，删除年龄猜测；架构字符串由同一规范化函数生成。

## 契约区

### 范围

- 测试 PG 所有权：每个 worktree 使用独立 compose project（由 canonical root 派生）或使用全局 registry 管理所有 worktree 的 runs；关闭会话前必须证明没有任何活跃 run。
- 活跃判定：以 PID 存活 + 运行期 heartbeat 为权威，删除“超过 2 小时即非活跃”的年龄上限；测试执行期间持续更新 `last_activity`；死进程/陈旧 run 仍可回收。
- 部署引导：`pin_base_images.sh` 的宿主 arch 与 daemon arch 共用同一映射 helper，支持 `x86_64|amd64→amd64`、`aarch64|arm64→arm64`；新增 amd64 静态用例。
- 门禁矩阵：把翻译 API/服务用例纳入 `docs/blueprint/testing.md` 的 full PG 门禁说明，与 t110 修复后的测试协同。

### 非范围

- 测试数据库 schema 隔离算法与迁移执行器。
- 生产部署的 registry/代理拓扑。
- 翻译功能本身的实现（t110）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：两个 worktree 同时运行测试时各自获得互不干扰的测试 PG 会话；worktree A 执行 `session-end` 或 reaper 关闭后，worktree B 的连接与正在运行的测试不中断。
- [ ] AC-002：运行超过 2 小时的活跃测试 run 不会被 reaper 关闭；执行期间 heartbeat 持续更新，结束后会话可在空闲阈值后正常回收。
- [ ] AC-003：PID 已死亡的陈旧 run 仍会被清理，不因取消年龄上限而永久占用会话。
- [ ] AC-004：`pin_base_images.sh` 在 amd64 宿主/daemon 上向 skopeo 传递 `amd64`，在 arm64 上传递 `arm64`；静态测试覆盖 `x86_64`、`amd64`、`aarch64`、`arm64` 四种输入。
- [ ] AC-005：`docs/blueprint/testing.md` 明确列出翻译 API/服务用例属于 full PG 门禁；t110 修复后的 `test_translation_api.py` 在 full PG 门禁中实际执行并通过。
- [ ] AC-006：测试工具相关单测、脚本静态检查与项目门禁全量通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-001 的真实双 worktree 并发用临时 worktree + 两个测试进程模拟；无法在单进程测试中完美复现时，用独立 compose project 名与全局 registry 断言替代，并在实施笔记记录实测命令。
- 其余 AC 全部可自动测试。

## 上下文区

- 关联 spec：docs/specs/testing_quality.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已核对 `test_pg_runtime.py:30-33,258-278,334-345,418-419` 与 `pin_base_images.sh:39-44,92-102`；本机为 arm64，未能实测 amd64 导入。

### 有意不测

- 真实多主机 CI 并发：用本机多 worktree 模拟，不引入 CI 供应商。
- 真实 registry 拉取：沿用 p082 的固定 skopeo 与本地 daemon 导入路径。

### 测试策略

- 扩展 `tests/scripts/test_test_pg_runtime.py`：跨 worktree 所有权、heartbeat、长跑不回收、死 PID 回收。
- 扩展 `tests/scripts/test_pin_base_images_bootstrap.py`：arch 映射参数化。
- 运行真实双 worktree 并发命令并记录到实施笔记；all project 门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。compose project 与 skopeo arch 参数均为已核实内部/工具契约。

### 风险与回退

- 风险：每 worktree 独立 compose project 会增加容器数量；全局 registry 需要跨 root 文件锁；heartbeat 线程可能影响测试退出。
- 回退：撤回实现 commit；恢复共享 compose project 与年龄上限；在文档中明确单 worktree 限制并禁止并发。

### 依赖与约束

- 依赖 t083 的会话生命周期与 p082 的 pinned skopeo 引导。
- 约束：不得破坏共享 PG 的 loopback 绑定与专用密码；reaper 清理前必须 fail-closed 证明无活跃 run。

### Finalization 时更新的 blueprint

- `docs/specs/testing_quality.md`：测试 PG 所有权、heartbeat 与回收规则。
- `docs/blueprint/testing.md`：翻译用例门禁矩阵与并发测试说明。
- `docs/blueprint/decisions/YYYYMMDD_test_session_ownership.md`：全局会话所有权决策。
