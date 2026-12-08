# Task review t115（reviewer_focus: 代码）

- task：`t115_translation_api_key_password_storage`
- spec：`docs/tasks/t115_translation_api_key_password_storage/task.md`
- diff_anchor：`7874ffd08948428212a96a7111a697a5634fac31`
- target：`git diff 7874ffd08948428212a96a7111a697a5634fac31`
- round：1
- reviewed_at：2026-12-05T05:56:00+08:00

reviewed_scope: 7ee3a9812e8ce949

## Findings

本轮代码审查未发现缺陷（0 findings）。各审查维度核验结果如下：

- 安全与零泄漏：`TRANSLATION_API_KEY_CREDENTIAL_REF = 'setting:translation_api_key'` 不使用 `env:` 或 `keyring:` 前缀，经 `CompositeCredentialStore` 恒定路由至 `DbCredentialStore`（`credential_secrets` 表 AES-GCM 加密落库），绝不写入 `app_settings` 明文表；`update_translation_api_key` 严格拦截控制字符（`<32` 或 `127`）防止请求头注入；`SettingsDTO` 与 `SettingsOut` 仅暴露布尔状态 `translation_api_key_configured`，`GET /api/settings`、`PUT /api/settings` 响应体及 `TranslationService` 异常/日志均不回显或拼接密钥原文；前端 `SettingsModal.tsx`（`ST17`）使用 `type="password"` 与 `autoComplete="new-password"`，保存成功后立即清空本地密码框草稿。
- 零兼容包袱：`MailCoreConfig` 与 `load_config` 已彻底移除 `translation_api_key_ref` 及环境变量 `MAIL_CORE_TRANSLATION_API_KEY_REF`（亦不读取 `MAIL_CORE_TRANSLATION_API_KEY`）；`PUBLIC_SETTING_KEYS`、`TRANSLATION_SETTING_KEYS` 与 `translation_config_from_settings` 已全部移除 `translation_credential_ref`，且 `_is_secret_key` 继续拦截公开 `settings` 字典中任何包含 `api_key`、`secret`、`password`、`token` 的键；`baseline.py`、`alembic/env.py` 与 `20261204_0001_clean_slate_baseline.py` 通过幂等 `purge_legacy_app_settings` 清理 `app_settings` 中存量残留的 `translation_credential_ref` 与 `translation_target_lang`，同时遵守单一 clean-slate 基线迁移约束。
- 正确性与事务一致性：`DbCredentialStore.get_secret`、`DictCredentialStore.get_secret` 与 `CompositeCredentialStore.get_secret` 均支持传入当前事务 `session`，确保 `update_settings_app` 在同一 `_run_in_session()` 事务内执行 `update_public_settings` 与 `update_translation_api_key` 后，`is_translation_api_key_configured(session)` 能立即准确读取未提交状态，任一步失败整体回滚；`clear_translation_api_key=True` 且同时传入非空 `translation_api_key` 时抛出 `ValueError`（映射 HTTP 400），仅留空时保留现有密文，输入新值时覆盖密文，仅置位清除时调用 `delete_secret`；`TranslationService._api_key()` 仅从 `TRANSLATION_API_KEY_CREDENTIAL_REF` 读取密钥，缺失或空白时在调用 `urlopen_outbound` 之前即抛出 `TranslationNotConfigured`（映射 HTTP 503，零出站请求）。
- OpenAPI 与文档同步：`schemas/openapi.json`、`src/frontend/src/api/generated/schema.ts`、`src/frontend/src/api/client.ts`、`src/frontend/src/components/SettingsModal.tsx` 以及 `config/.env.example`、`src/mail_core/README.md`、`docs/blueprint/conventions.md`、`docs/specs/inbox_ui_and_search.md` 均已与后端契约同步更新，无残留旧字段或文档漂移。

## 结论

代码改动完整闭环 `t115` 契约要求，密钥加密存储边界、同事务读写一致性、冲突参数拒绝、无密钥 fail-closed 零出站保护及历史配置清理均实现严密，无遗留兼容包袱或密钥泄漏路径。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核验 `TRANSLATION_API_KEY_CREDENTIAL_REF`（`setting:translation_api_key` 路由至 `DbCredentialStore` AES-GCM）、`update_translation_api_key`、`SettingsOut.translation_api_key_configured` 及 `SettingsModal.tsx` 密码框逻辑，密钥不入 `app_settings` 且 `GET/PUT /api/settings` 响应绝不含密钥原文。
- AC-0002：TICK-VALID，re_verified。核验 `update_translation_api_key` 的留空保留、新值 `put_secret` 覆盖、`clear=True` 执行 `delete_secret`（同时传非空 key 抛 400）及 `CredentialStore.get_secret(..., session=session)` 同事务状态回读逻辑，前端清除确认与状态展示闭环。
- AC-0003：TICK-VALID，re_verified。核验 `PUBLIC_SETTING_KEYS`/`TRANSLATION_SETTING_KEYS` 移除 `translation_credential_ref`、`_is_secret_key` 拦截秘密键并在同一事务回滚、`config/models.py` 与 `loader.py` 移除环境变量引用及 `purge_legacy_app_settings` 幂等清理存量行。
- AC-0004：TICK-VALID，re_verified。核验 `TranslationService._api_key()` 仅读取 `TRANSLATION_API_KEY_CREDENTIAL_REF`，未配置或清除后在 `urlopen_outbound` 前抛 `TranslationNotConfigured`（HTTP 503 零出站），且上游报错处理与日志不回显密钥原文。
- AC-0005：TICK-VALID，trust_prior。代码审查确认 `schemas/openapi.json` 与 `src/frontend/src/api/generated/schema.ts` 契约一致，结合沙盒实跑通过记录（OpenAPI/schema 零漂移、后端 97 passed、前端 61 passed 及 `tsc -b && vite build`、`css:check`、`oxlint` 通过；完整 Docker PG 与 Playwright 受沙盒限制待宿主环境最终复跑）。

coverage = 4 / 5

verdict: PASS
