# 008 专用 PostgreSQL 测试生命周期（t013）（2026-10-22）

- **决策**：本地复用固定测试容器，每轮建立独立测试库；CI 使用一次性隔离容器。不复用业务 PostgreSQL、密码或卷。
- **保护**：销毁前同时验证专用容器、PG cluster identity、数据库所有权标记和仓库运行记录；不得仅凭库名前缀判断可删除。
- **状态**：runtime 安全保护与 t014 测试隔离已验证；最终两个固定 seed 完整数据库套件均通过，仍有两项真实 IMAP 测试待 t016 启用协议服务。
- **状态变更注记（2026-12-05 补）**：本条中「固定测试容器」与「CI 一次性隔离容器」已被 [20261130_test_session_ownership.md](20261130_test_session_ownership.md)（按 worktree 派生独立 Compose project 与动态 loopback 端口、进程身份心跳判活）及 [20261022_ci.md](20261022_ci.md) 本地门禁口径取代；真实 Dovecot IMAP 服务亦已随测试会话统一启用，现行机制见 [testing.md](../testing.md)「PostgreSQL 测试运行时」。本条保留作早期演进记录。
