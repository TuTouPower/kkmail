# Task spec

## 背景

用户在「设置 → 通用 → 翻译服务」中使用服务端翻译时，原本的 `translation_credential_ref` 字段设计为填写部署环境提供的凭据引用（如 `env:...`），但该字段直接存入 `AppSetting` 明文表并经 `GET /api/settings` 原样回显，导致用户在界面直接填入真实 API Key 时发生明文落库与回显风险（p122）。用户已明确拍板产品架构决策：**只支持界面密码输入，不兼容其他情况**（彻底移除凭据引用间接层与环境变量密钥注入路径）。

## 契约区

### 范围

- 彻底移除翻译服务的凭据引用间接层（`translation_credential_ref` 设置键、`MAIL_CORE_TRANSLATION_API_KEY_REF` 与 `MAIL_CORE_TRANSLATION_API_KEY` 环境变量加载路径），`PUBLIC_SETTING_KEYS` 严禁再接受 `translation_credential_ref` 或任何翻译密钥明文键；升级迁移自动清理历史残留的 `translation_credential_ref` 明文设置项。
- 翻译服务 API Key 唯一录入入口为应用内「设置 → 通用 → 翻译服务」的密码框（`type="password"`）：
    - `PUT /api/settings` 接收可选的独立密文字段 `translation_api_key` 与显式清空标志 `clear_translation_api_key`，经 `CredentialStore`（数据库 AES-GCM 加密表 `credential_secrets`，固定键 `setting:translation_api_key`）加密存储，严禁写入 `app_settings` 明文表。
    - `GET /api/settings` 与 `PUT /api/settings` 响应仅返回布尔状态 `translation_api_key_configured`（标识当前是否已保存非空密钥），在任何接口响应、异常消息与日志中永不回显密钥明文。
    - 编辑其他翻译设置且密码框留空时，保持已加密保存的密钥不变；输入非空新值时覆盖更新；显式触发清除时删除已存密钥。
- `TranslationService` 仅从加密 `CredentialStore` 的固定翻译密钥槽读取 API Key；已启用服务端翻译但未配置或已清除密钥时，翻译调用稳定失败关闭（HTTP 503，给出可操作中文提示），且零外部出站请求。
- OpenAPI 契约（`schemas/openapi.json`）与前端生成类型（`src/frontend/src/api/generated/schema.ts`）同步更新并通过漂移门禁。

### 非范围

- 翻译端点 URL 规范化、翻译专用私有/回环开关与设置反馈隔离（已在前置任务 `t114` 完成）。
- 全局 49 项界面冗余解释性文案清理（在后继任务 `t116` 统一收口）。
- 邮箱账户（IMAP / OAuth）的 `CredentialStore` 体系及非翻译类环境变量凭据。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：在「设置 → 通用 → 翻译服务」密码框输入 API Key 并保存后，密钥经加密存储且不写入 `app_settings` 明文表；`GET /api/settings` 与 `PUT /api/settings` 响应返回 `translation_api_key_configured: true`，响应体任意字段均不包含所填密钥原文。
- [x] AC-0002：已保存翻译密钥后，仅修改翻译模型、超时或字符上限并保持密码框为空保存时，原有密钥保持有效不被清空；输入新密钥保存后覆盖旧密钥；点击清除密钥并确认保存后，`translation_api_key_configured` 变为 `false` 且加密存储记录被移除。
- [x] AC-0003：`PUT /api/settings` 传入旧键 `translation_credential_ref` 或在公开 `settings` 字典内夹带任何密钥键时返回 HTTP 400 拒绝且零落库；环境变量 `MAIL_CORE_TRANSLATION_API_KEY` / `MAIL_CORE_TRANSLATION_API_KEY_REF` 不再被读取或生效；升级迁移清除存量 `app_settings` 中的 `translation_credential_ref` 行。
- [x] AC-0004：启用服务端翻译并通过界面保存有效端点、模型与 API Key 后，翻译请求携带该 Bearer Key 正常完成翻译；未保存密钥或清除密钥后发起翻译返回 HTTP 503 未配置提示且不发起任何上游网络请求；上游报错时日志与响应绝不泄露密钥原文。
- [x] AC-0005：OpenAPI 导出与前端 schema 生成零漂移，后端完整 PG 套件、前端单测/类型检查/构建与快速 E2E 门禁全部通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。

## 上下文区

- 关联 spec：docs/specs/inbox_ui_and_search.md
- 来源：p122（用户 2026-12-05 拍板：只支持界面密码输入，不兼容 `env:` / `keyring:` 引用或其他录入路径）。

### 有意不测

- 真实第三方云端大模型商业网关计费与鉴权策略差异：用本地受控 HTTP fixture 严格核验 `Authorization: Bearer <key>` 请求头与脱敏行为。

### 测试策略

- 后端单测与 PG 集成测试：`test_settings_store.py`、`test_translation_service.py`、`test_translation_api.py` 与迁移门禁 `test_migration_validation.py` 覆盖加密写入、不回显、空输入保留、显式清除、拒绝 `translation_credential_ref`、忽略旧环境变量、历史残留清理及端到端翻译请求头验证。
- 前端组件测试与快速 E2E：`SettingsModal.test.tsx` 与 `tests/e2e/settings_workspace.spec.ts` 覆盖密码框录入、已配置状态展示、留空保留与清除交互。
- OpenAPI 与全量门禁：`scripts/export_openapi.py --check`、`npm run openapi:check`、`test_cmd`、`blackbox_verify` 及完整 PG 套件。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。

### 风险与回退

- 风险：旧测试与文档大量使用 `translation_credential_ref` / `MAIL_CORE_TRANSLATION_API_KEY_REF` 构造夹具，切换单一密码通道时需完整更新测试夹具与契约文档。
- 回退：整提交回退并降级新增的数据清理迁移版本。

### 依赖与约束

- 依赖：`t114`（翻译服务设置卡片重构与反馈作用域隔离）。
- 约束：遵守零兼容性负担铁律，不保留 `env:` / `keyring:` 分支；密钥在数据库中必须经 `CredentialStore` 加密，严禁出现在 `app_settings`、API 响应或日志中。

### Finalization 时更新的 blueprint

- `docs/blueprint/conventions.md`：第十六节更新翻译密钥唯一界面密码框加密存储契约，移除 `credential_ref` 与环境变量密钥描述。
- `config/.env.example`：移除 `MAIL_CORE_TRANSLATION_API_KEY_REF` 与 `MAIL_CORE_TRANSLATION_API_KEY` 配置项并更新注释。
- `src/desktop/startup.js`：如有透传已废弃翻译密钥环境变量的白名单键则同步清理。
- `docs/specs/inbox_ui_and_search.md`：登记 `t115` 并同步翻译服务密钥配置契约。
