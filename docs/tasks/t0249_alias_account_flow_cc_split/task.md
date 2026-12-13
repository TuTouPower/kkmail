# Task spec

## 背景

- 来源：`t0244` Round 2 代码审阅遗留（`t0244_code_f0007`，`minor`）
- 内容：拆分收件别名校验与账户 OAuth 入口中含短路布尔运算符圈复杂度 ≥ 15 的函数（`src/mail_core/accounts/oauth_flow.py` `consume_oauth_flow_for_create`、`src/mail_core/mail/application/accounts.py` `update_account_app` 的 `prefetched_aliases` 解析、`src/mail_core/mail/domain/recipient_aliases.py` `_clean_addr_spec` / `extract_provider_aliases`），将校验表与入口参数解析提取为单一职责纯函数与清晰编排 helper，保持现有语义与测试全绿。
