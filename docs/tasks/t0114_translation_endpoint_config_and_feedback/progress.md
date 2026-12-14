---
tid: "t0114"
slug: "translation_endpoint_config_and_feedback"
title: "翻译服务设置可用性：本地端点放行、地址补全与反馈隔离"
kind: "entry"
created_at: "2026-12-05T04:15:18+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: "account_connection,inbox_ui_and_search"
note: "来源 p121；用户 2026-12-05 实报本地回环端点被 SSRF 策略拒绝、设置反馈重复、base URL 期望自动补全"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 实施笔记（2026-12-05，main）

- 端点保守规范化：`src/mail_core/translation_contract.py` 新增 `normalize_translation_endpoint`，对空路径/`/` 补 `/v1/chat/completions`、对 `/v1` 与 `/v1/`（排除 `//v1` 歧义后缀）补 `/chat/completions`、对 `/chat/completions`（排除 `//chat/completions`）原样保留含查询参数，拒绝 `#` 片段与无法识别路径并返回可操作中文提示；`load_config`、`settings_store.update_public_settings` 与 `TranslationService._validate_endpoint` 共用同一函数。
- 翻译专用私网放行与 fail-closed：新增配置字段 `translation_allow_private_hosts`（默认 `False`，支持 `MAIL_CORE_TRANSLATION_ALLOW_PRIVATE_HOSTS` 与持久化设置项 `translation_allow_private_hosts`），仅在翻译配置校验、设置写入与 `TranslationService._outbound_policy` 构造局部 `OutboundSecurityPolicy`，不修改全局 `allow_private_hosts`，确保 IMAP、远程图片代理与 OAuth/Graph 出站边界不受影响。关闭开关时写库拒绝与运行时静态/DNS 拦截均返回可操作中文指引（路由 `/api/mail/translation/limits` 与 `/api/mail/messages/{id}/translate` 统一映射 HTTP 403 `translation_private_target_blocked`，前端 `translationProvider.ts` 经 `classifyServerFailure` 原样呈现）。
- 设置反馈隔离与即时回显：`SettingsModal.tsx` 将作用域拆分为 `general`（时间与同步）、`translation`（翻译服务）、`allowedSenders`（远程图片放行）与 `password`，各自独立维护 pending 与 `<Status>` 节点；保存成功后即时 `qc.setQueryData(queryKeys.settings, res.settings)` 回显后端规范化完整端点。
- 测试替换理由：`tests/mail_core/test_settings_store.py` 整体删除旧契约用例 `test_update_settings_rejects_invalid_translation_endpoint` 与 `test_update_settings_normalizes_valid_translation_endpoint`（旧契约对 `/v1` 不自动补全且返回英文 `SSRF protection`），由 `t114` 参数化新契约测试集替代。
- 环境边界记录：当前 macOS Seatbelt 会话沙盒限制访问已连接目录外的 `/Users/karson/.orbstack` 且拦截 TCP `bind`/`connect`，因此除编写 `@_db_required` PG 端到端测试与 `ThreadingHTTPServer` 用例外，额外增加基于 `socket.socketpair()` 的真实 HTTP 字节流 + `OutboundSecurityPolicy` + FastAPI 路由集成测试确保沙盒内全链路可测。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T05:28:00+08:00)

Round 1 零 finding：独立 code reviewer 与 test reviewer 均判定 PASS，全部 `AC-001`～`AC-007` 复核为 `TICK-VALID`。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：前端全量 `(cd src/frontend && npm test && npx tsc -b && npm run build && npm run lint)` 通过（含 `SettingsModal.test.tsx` 37 passed、`translationProvider.test.ts` 18 passed、`openapi:check`、`css:check`）；后端单测与 `socketpair` 协议栈/路由测试 `KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/pytest --no-cov tests/mail_core/test_translation_service.py -k "not local_protocol_server and not t114_translation_allow_private_hosts_enables_local" tests/mail_core/test_settings_store.py tests/mail_core/test_config.py tests/mail_core/test_clean_slate_invariants.py` 94 passed；`scripts/export_openapi.py --check` 47 paths 零漂移；`scripts/check_doc_sensitive.py docs --check` 0 违规。完整 Docker PG 容器套件受沙盒 `/Users/karson/.orbstack` 与 TCP 限制未在沙盒内拉起，已补齐 `@_db_required` 集成用例供宿主环境复核。
- 黑盒：Vitest DOM 组件多卡片交互与 `socketpair` HTTP 协议闭环通过（Playwright 本地端口绑定受同一沙盒 TCP 限制）。
- review：Round 1 `review_code.md` = PASS，`review_test.md` = PASS（0 finding，`reviewed_scope: b000bf52b9255f32`）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 翻译服务端点支持 OpenAI 兼容根地址、`/v1` 与完整 `/chat/completions` 地址保守规范化并即时回显，未知路径直接拒绝不猜测；新增默认关闭且仅作用于翻译服务的「允许私有/回环端点」开关与中文可操作阻止提示；设置页三张卡片反馈与 pending 状态彻底隔离。
- 遗留：无。

### 长期文档闭环

- `docs/specs/inbox_ui_and_search.md`：front matter `tasks` 登记 `t114` 并同步设置反馈隔离与翻译端点规范化契约。
- `docs/specs/account_connection.md`：front matter `tasks` 登记 `t114` 并明确翻译私网开关不放宽账户与远程图片出站安全策略。
- `docs/blueprint/conventions.md` 与 `config/.env.example`：同步更新第五.8节、第十六.1节及翻译环境变量说明。
