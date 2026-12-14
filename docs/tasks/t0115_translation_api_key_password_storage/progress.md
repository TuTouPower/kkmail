---
tid: "t0115"
slug: "translation_api_key_password_storage"
title: "翻译服务密钥改为纯界面密码框加密存储并移除凭据引用"
kind: "entry"
created_at: "2026-12-05T04:32:12+08:00"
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
depends_on: "t0114"
conflicts_with: ""
spec: "inbox_ui_and_search"
note: "来源 p122；用户拍板只支持界面密码输入、加密入库不回显，彻底移除凭据引用间接层"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 实施笔记（2026-12-05，main）

- 密文存储与零回显契约：`src/mail_core/accounts/settings_store.py` 新增固定凭据键 `TRANSLATION_API_KEY_CREDENTIAL_REF = "setting:translation_api_key"`，经 `CompositeCredentialStore` 恒定路由至 `DbCredentialStore`（`credential_secrets` 表 AES-GCM 加密落库），绝不写入 `app_settings` 明文表；`update_translation_api_key` 拒绝控制字符（`<32` 或 `127`）并支持留空保留、输入新值覆盖、`clear_translation_api_key: true` 删除密文（同时传非空 `translation_api_key` 与 `clear_translation_api_key: true` 抛 `ValueError` 返回 HTTP 400）。`SettingsDTO` / `SettingsOut` 仅返回布尔字段 `translation_api_key_configured`，`GET /api/settings` 与 `PUT /api/settings` 永不回显密钥原文。
- 同事务状态一致性：`DbCredentialStore.get_secret`、`DictCredentialStore.get_secret` 与 `CompositeCredentialStore.get_secret` 统一支持透传当前事务 `session`，使 `update_settings_app` 在同一 `_run_in_session()` 事务内写入或清除密钥后能立即读取准确的 `translation_api_key_configured` 状态，任一步失败整体回滚。
- 彻底移除凭据引用与环境变量间接层：按用户明确决策（只支持界面密码输入，不兼容其他情况），从 `MailCoreConfig`、`load_config`、`PUBLIC_SETTING_KEYS`、`TRANSLATION_SETTING_KEYS`、`translation_config_from_settings`、`TranslationService` 与前端 `SettingsModal.tsx`（`ST17`）彻底移除 `translation_credential_ref`、`translation_api_key_ref` 及 `MAIL_CORE_TRANSLATION_API_KEY*` 环境变量支持；`baseline.py`、`alembic/env.py` 与 `20261204_0001_clean_slate_baseline.py` 通过幂等 `purge_legacy_app_settings` 清理存量 `translation_credential_ref` 行，保持单一 clean-slate 基线迁移不变。
- 前端密码框直录与清除：`SettingsModal.tsx`（`ST17`）移除「凭据引用」输入框，改为 `type="password"`（`autoComplete="new-password"`）的「API 密钥」输入框、已配置/未配置状态标识及二次确认的「清除已保存密钥」动作；保存成功后立即清空本地密码草稿且 DOM 不残留密钥原文。
- 测试替换理由：`tests/mail_core/test_settings_store.py`、`tests/mail_core/test_config.py` 与 `tests/mail_core/test_translation_api.py` 中断言旧 `translation_credential_ref` / `translation_api_key_ref` 契约及旧迁移锚点的用例整函数替换为 `test_t115_*` 新契约测试集（先红后绿）。
- 环境边界记录：当前 macOS Seatbelt 沙盒限制访问 `/Users/karson/.orbstack` 与本地 TCP `bind`/`connect`，因此后端通过真实 `DbCredentialStore` + SQLite 内存 ORM + `socket.socketpair()` HTTP 协议栈与 FastAPI 路由集成测试覆盖完整加密、零回显、Bearer 透传及未配置 503 零出站闭环，同时保留 `@_db_required` 用例供宿主 Docker PG 环境复跑。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T05:56:00+08:00)

Round 1 零 finding：独立 code reviewer 与 test reviewer 均判定 PASS，全部 `AC-001`～`AC-005` 复核为 `TICK-VALID`。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：后端单测与路由/加密集成测试 `KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/pytest --no-cov tests/mail_core/test_settings_store.py tests/mail_core/test_config.py tests/mail_core/test_clean_slate_invariants.py tests/mail_core/test_translation_service.py -k "not local_protocol_server and not t114_translation_allow_private_hosts_enables_local"` 97 passed, 2 skipped；前端 `npm --prefix src/frontend test -- SettingsModal.test.tsx settings_redesign.test.tsx translationProvider.test.ts` 61 passed（其中 `SettingsModal.test.tsx` 38 passed）；`scripts/export_openapi.py --check` 与 `npm --prefix src/frontend run openapi:check`（47 paths, 63 schemas 零漂移）、`npm --prefix src/frontend run css:check`、`npm --prefix src/frontend run build`（`tsc -b && vite build`）、`npm --prefix src/frontend run lint`（`oxlint --deny-warnings`）、`md_format.py --changed`、`scripts/check_doc_sensitive.py docs --check` 全部通过。完整 Docker PG 容器套件与 Playwright 本地端口套件受沙盒 `/Users/karson/.orbstack` 与 TCP 限制未在沙盒内拉起。
- 黑盒：Vitest DOM 密码录入/留空保留/覆盖/清除交互与 FastAPI 全路由 + `DbCredentialStore` AES-GCM 密文验证闭环通过。
- review：Round 1 `review_code.md` = PASS，`review_test.md` = PASS（0 finding，`reviewed_scope: 7ee3a9812e8ce949`）。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 翻译服务 API 密钥改为纯前端设置页 `type="password"` 直录并经 `DbCredentialStore`（`credential_secrets` AES-GCM）加密存储，`GET/PUT /api/settings` 仅暴露布尔状态 `translation_api_key_configured` 且零明文回显；支持留空保留、输入新值覆盖与显式清除；彻底移除 `translation_credential_ref`、`translation_api_key_ref` 及相关环境变量兼容层，并幂等清理存量残留配置。
- 遗留：无。

### 长期文档闭环

- `docs/specs/inbox_ui_and_search.md`：front matter `tasks` 登记 `t115`，同步更新翻译服务密钥密码框直录、加密落库与 `translation_api_key_configured` 契约。
- `docs/blueprint/conventions.md`、`src/mail_core/README.md` 与 `config/.env.example`：同步更新翻译密钥存储边界，移除已废弃的 `translation_credential_ref` 与 `MAIL_CORE_TRANSLATION_API_KEY_REF` 说明。
