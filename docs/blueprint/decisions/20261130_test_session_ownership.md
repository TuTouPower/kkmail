# 20261130 测试服务会话所有权、心跳与动态端口

## 背景

测试 PG/IMAP 曾使用固定 Compose project `kkmail_test`、固定宿主端口 15433/1143，而会话状态文件位于各 worktree 的 `.scratch`。多个 worktree 会误以为拥有同一组容器：任一 worktree 执行 `session-end` 或 reaper 都会拆掉其他 worktree 正在使用的 PG，固定端口也无法双开，共享 IMAP fixture 状态互相污染。活跃判定又依赖“运行不足 2 小时且包装器 PID 存活”，长跑被误回收；包装器退出而 pytest 子进程仍使用数据库、PID 复用、心跳滞后与身份核验失败都没有明确规则；`ensure_session` 与 `register_run` 之间的窗口允许关闭操作拆掉正在分配的 run。

部署引导另有架构字符串分裂：宿主 `x86_64` 被映射为 OCI `amd64`，但 daemon 的 `target_arch` 只把 `aarch64` 映射为 `arm64`，amd64 Linux 上 skopeo 以 `--override-arch x86_64` 拉取失败；arm64 开发机掩盖问题。

## 决策

1. **每 worktree 资源所有权**：compose project 名由 canonical worktree root 的 SHA-256 前缀派生（`kkmail_test_<12hex>`）。PG 与 IMAP 全部使用 `127.0.0.1::<container>` 由 OS 分配宿主端口，启动后从容器 inspect 读取并写入该 worktree 的 session；关闭/回收只操作本 project。旧全局 project `kkmail_test` 的资源一律视为未知归属：只输出诊断，拒绝回收。
2. **两阶段 run 所有权**：`ensure_session` 之后，`begin_run` 在同一会话锁内校验 session id 并登记 `active_runs`，然后才创建数据库；若会话被替换则 `begin_run` 返回失败并重试。关闭、stale 重建与显式 `cleanup` 在锁内先证明没有活跃/不可核验 run，再清理数据库并销毁本 project 容器。
3. **进程身份 + 心跳为唯一权威**：登记包装器与 pytest/迁移子进程的 `(pid, start marker)`；start marker 来自 `/proc/<pid>/stat` 或 `ps -o lstart=`，用于阻止 PID 复用。运行期每 10 秒更新 run heartbeat 与 session `last_activity`。任何登记进程仍为同一进程即 active；PID 存活但心跳滞后仍保留；身份不可核验 fail-closed 保留并标记 degraded；仅当全部登记进程死亡且 heartbeat 60 秒 grace 过期后才可回收。删除固定 2 小时年龄上限。
4. **单点架构规范化**：`pin_base_images.sh` 使用同一 `normalize_arch` helper 处理宿主与 daemon 架构，接受 `x86_64|amd64→amd64`、`aarch64|arm64→arm64`，未知架构显式失败；本机构件选择仍按宿主 arch。
5. **门禁可取证**：翻译 API/服务用例明确属于 full PG 门禁；门禁运行后以 JUnit 中实际收集并通过的 nodeid 作为证据，而不是仅在矩阵里声明。

## 影响

- compose 配置不再提供固定端口覆盖；手工 `start-mail-core-imap.sh` 会打印本 worktree 的动态端口。
- `pg_dump`/`pg_restore` 包装器从会话（或 `KKMAIL_TEST_PG_CONTAINER`/`KKMAIL_TEST_PG_PORT`）解析容器与端口，不再硬编码 `kkmail_test-postgres-1` 和 15433。
- 全栈 E2E 从会话读取 PG/IMAP 端口并登记自身运行，避免长 E2E 被 reaper 误回收。
- 旧格式 session/run 记录无法通过新所有权校验时 fail-closed，需要人工结束或重建；这是有意的安全取舍。
- 失效的“2 小时年龄上限”测试整体替换为身份/心跳/竞态语义测试；新增双 worktree 真实验证作为行为证据。
