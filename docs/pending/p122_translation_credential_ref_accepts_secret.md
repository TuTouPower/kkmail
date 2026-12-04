---
pid: "p122"
slug: "translation_credential_ref_accepts_secret"
status: "closed"
resolution: "transferred"
reason: "用户拍板只支持界面密码输入并移除凭据引用，转交 t115 实施"
fix_ref: "t115"
---
# p122 翻译凭据引用字段接受真实密钥并明文入库

- 来源：用户提出（2026-12-05，p121 复现截图暴露）。用户在「凭据引用」填入真实密钥 `wbk_...`，界面说明为「只填引用名；密钥本体由部署环境提供」。
- 内容：评估并收敛翻译凭据引用的输入契约。当前 `update_public_settings` 只做空白校验，任意字符串都会作为公开 `AppSetting` 明文入库并由 `GET /api/settings` 回显；`TranslationService` 使用时由 `CompositeCredentialStore._pick` 把非 `env:`/`keyring:` 引用路由到 DB 凭据表，查不到则 503。风险：用户把真实密钥当引用填入后，密钥被明文持久化并回显；端点校验通过时该写入会成功。未确认原因：DB 凭据引用允许任意名称，直接要求 scheme 可能误伤运维预置引用，需先核实翻译凭据实际支持的引用来源与产品契约。若确认应收敛，再决定是限制 `env:`/`keyring:`、增加输入格式提示、禁止疑似密钥值，还是提供独立的密钥录入通道。
- 线索：`src/mail_core/accounts/settings_store.py:29-61`（无引号格式校验）、`src/mail_core/security/credentials.py:104-113`（引用路由）、`src/mail_core/translation/service.py:67-70`（取密钥失败映射）、`src/frontend/src/components/SettingsModal.tsx:586`（界面提示）。用户截图中实际值不需保留。
- 处理：t115；resolution=transferred；reason=用户拍板只支持界面密码输入并移除凭据引用，转交 t115 实施
