# Task review t115（reviewer_focus: 测试）

- task：`t115_translation_api_key_password_storage`
- spec：`docs/tasks/t115_translation_api_key_password_storage/task.md`
- diff_anchor：`7874ffd08948428212a96a7111a697a5634fac31`
- target：`git diff 7874ffd08948428212a96a7111a697a5634fac31`
- round：1
- reviewed_at：2026-12-05T05:56:00+08:00

reviewed_scope: 7ee3a9812e8ce949

## Findings

本轮针对 `git diff 7874ffd08948428212a96a7111a697a5634fac31` 的全部 5 个测试文件改动及门禁实跑记录完成逐项审查，未发现阻塞性或实质性测试缺陷（0 finding）。各审查维度核验结果如下：

1. 测试可信度核验：
    - 真实加密与零明文落库：`tests/mail_core/test_settings_store.py` 中的 `test_t115_encrypted_translation_api_key_lifecycle_and_no_plaintext_echo` 与 `tests/mail_core/test_translation_service.py` 中的 `test_t115_api_settings_and_translate_password_only_encrypted_and_ignores_env` 均接入真实 `DbCredentialStore` 与 ORM 模型（`CredentialSecret`、`AppSetting`），直接断言 AES-GCM 密文字节不含明文（`raw_secret.encode() not in stored_row.ciphertext`）、`app_settings` 表无任何密钥落库、解密结果与原文一致，未使用伪造存储桩绕过加密链路。
    - API 响应与前端 DOM 零明文回显：后端全路由测试校验 `GET /api/settings` 与 `PUT /api/settings` 仅返回 `translation_api_key_configured: true` 且响应体全文不含所存密钥原文；前端 `src/frontend/src/components/SettingsModal.test.tsx` 校验密码框为 `input[type="password"]`、无「凭据引用」残留文案、保存后清空输入框且 `container.innerHTML` 不含密钥原文。
    - 真实 Bearer 鉴权头与未配置零出站：通过真实 FastAPI `app` 驱动 `/translate` 路由，捕获上游收到的请求头列表 `auth_headers_seen`，确认保存有效密钥后精确透传 `Bearer <real_key>` 并返回 HTTP 200；未配置密钥（即使同时注入 `MAIL_CORE_TRANSLATION_API_KEY` 环境变量）或执行 `clear_translation_api_key: true` 后调用 `/translate` 立即返回 HTTP 503 且 `auth_headers_seen == []`，确证零上游网络出站。
2. AC 覆盖度核验：
    - `AC-0001` 至 `AC-0005` 均具备存储层单测、配置层单测、Alembic 升级迁移测试、FastAPI 全路由集成测试、前端交互单测及 OpenAPI/构建静态门禁的闭环覆盖。
3. 危险模式与改测方向扫描：
    - 扫描全部改动文件，不存在删减有效断言、放宽错误码、用 Mock 替代核心被测组件或吞没异常等危险模式。
    - 针对历史契约测试（`test_public_allowlist`、`test_translation_config_defaults_and_override`、`test_translation_config_from_settings_overrides_env` 及引用已删历史迁移版本 `20261129_0009` 的旧迁移测试），均采用整函数替换为 `test_t115_*` 并附书面注释说明旧契约变更依据，且具备先红后绿验证记录，严格符合 TDD 改测规范。

## 结论

- 改测方向复核：通过。4 处因废弃 `translation_credential_ref` / `translation_api_key_ref` 及历史迁移锚点更新而调整的旧测试均采用整函数替换并附清晰书面理由，未削弱任何既有回归保护。
- 本轮新发现：无（0 finding）。
- 未进表的提示：完整 Docker PostgreSQL 套件与 Playwright 快速 E2E 因 macOS Seatbelt 沙盒限制本地端口绑定未在沙盒内执行，建议在宿主无沙盒环境补齐这两项门禁实跑确认。
- 总体判断：测试设计与断言粒度扎实，真实覆盖了 `DbCredentialStore` AES-GCM 密文存储、API/DOM 零明文回显、废弃配置/环境变量阻断、历史配置清理以及 `/translate` 真实 Bearer 透传与 503 零出站保护，满足合入质量标准。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_settings_store.py`、`test_translation_service.py` 与 `SettingsModal.test.tsx` 已验证密码框录入保存后经真实 `DbCredentialStore` AES-GCM 加密且密文不含明文、`app_settings` 零密钥落库、`GET/PUT /api/settings` 返回 `translation_api_key_configured: true` 且响应体与 DOM 均不含密钥原文。
- AC-0002：TICK-VALID，re_verified。前后端测试已完整覆盖留空仅改模型时保留原密钥、输入新密钥覆盖旧值、传入 `clear_translation_api_key: true` 移除密文记录并将 `translation_api_key_configured` 置为 `false` 的完整生命周期。
- AC-0003：TICK-VALID，re_verified。`test_settings_store.py`、`test_config.py`、`test_translation_service.py` 与 `test_translation_api.py` 已验证 `PUT /api/settings` 传入 `translation_credential_ref` 或夹带密钥键返回 HTTP 400 且零落库、`MAIL_CORE_TRANSLATION_API_KEY*` 环境变量被完全忽略，且 `purge_legacy_app_settings` 精确清除存量 `translation_credential_ref` 行。
- AC-0004：TICK-VALID，re_verified。`test_translation_service.py` 全路由集成测试及全量 97 项后端通过用例已验证保存密钥后 `/translate` 携带真实 `Bearer <real_key>` 正常完成翻译、未保存或清除密钥后返回 HTTP 503 且 `auth_headers_seen == []` 零出站，上游异常响应与日志不泄露密钥原文。
- AC-0005：TICK-VALID，trust_prior。采信实施轮后端 97 passed、前端 61 passed、`export_openapi.py --check` 与 `openapi:check`（47 paths, 63 schemas 零漂移）、`css:check`、`tsc -b && vite build` 及 `oxlint --deny-warnings` 全部通过记录，Seatbelt 沙盒受限的 Docker PG 与 Playwright 门禁已登记待宿主环境复跑。

coverage = 4 / 5

verdict: PASS
