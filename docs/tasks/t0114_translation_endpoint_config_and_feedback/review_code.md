# Task review t114（reviewer_focus: 代码）

- task：`t114_translation_endpoint_config_and_feedback`
- spec：`docs/tasks/t114_translation_endpoint_config_and_feedback/task.md`
- diff_anchor：`b7ece98110e55e12284f5a6684e9d572345b4ac8`
- target：`git diff b7ece98110e55e12284f5a6684e9d572345b4ac8`
- round：1
- reviewed_at：2026-12-05T05:28:00+08:00

reviewed_scope: b000bf52b9255f32

## Findings

本轮代码审查未发现新增缺陷（0 findings）。各核心审查维度核验结果如下：

- **安全与 SSRF 隔离边界**：`translation_allow_private_hosts` 默认值为 `False`，仅在 `MailCoreConfig._validate_translation`、`settings_store.update_public_settings` 与 `TranslationService._outbound_policy` 中构造局部 `OutboundSecurityPolicy` 实例，未修改全局 `allow_private_hosts`，IMAP 私网主机、远程图片代理与 OAuth/Graph 出站仍保持默认私网拦截；关闭开关时保存私网端点在写库前即拦截，运行时对已存私网端点及建连期 DNS 解析命中私网场景分别通过 `_validate_endpoint`（`TranslationPrivateEndpointError`）与 `urlopen_outbound`（`NetworkSecurityError` 转 `TranslationTargetBlocked`）实现零出站 fail-closed，并在 `/translation/limits` 与 `/messages/{message_id}/translate` 统一映射为 HTTP 403 `translation_private_target_blocked`。
- **端点规范化与回退正确性**：`normalize_translation_endpoint` 保留空串清空语义，调用 `validate_http_url(trimmed, reject_private_syntax=False)` 拦截非法协议、凭据与非标准数字私网写法（如 `127.1`、`2130706433`），拒绝 URL fragment 与双斜杠歧义后缀（`//v1`、`//v1/`、`//chat/completions`），仅对根路径、`/v1`、`/v1/` 及完整 `/chat/completions` 执行确定性规范化并保留 `query` 参数，其余未知路径一律抛出可操作中文 `ValueError`；`load_config`、`settings_store` 与 `translation_config_from_settings` 的环境变量回退及设置覆盖链路一致。
- **前端反馈作用域隔离与交互回显**：`SettingsModal.tsx` 将状态作用域拆分为 `general`、`translation`、`allowedSenders` 与 `password`，三张设置卡片各自维护独立 pending 与 `<Status>` 渲染节点并在远程图片放行移除成功后清理残留错误；翻译表单启用 `noValidate` 避免浏览器原生 URL 校验拦截自定义提示，保存成功后立即调用 `qc.setQueryData(queryKeys.settings, res.settings)` 回显后端规范化 URL；`translationProvider.ts` 将 403 / `translation_private_target_blocked` 纳入 `classifyServerFailure` 并原样透传中文阻止提示。
- **契约与文档同步**：`src/desktop/startup.js`、`config/.env.example`、`docs/blueprint/conventions.md`、`docs/specs/inbox_ui_and_search.md` 与 `docs/specs/account_connection.md` 已与新增配置项、错误码及规范化语义同步更新，未触碰全局 `MAIL_CORE_ALLOW_PRIVATE_HOSTS` 语义或 t115 凭据加密范围。

## 结论

代码改动边界清晰，翻译端点保守规范化、翻译专用私网放行与 fail-closed 防护、以及前端卡片级反馈隔离均符合契约要求。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。代码核验确认 `normalize_translation_endpoint` 对根路径、`/v1`、`/v1/` 确定性补全为 `.../v1/chat/completions` 并原样保留完整 `.../chat/completions` 与查询参数，且 `update_public_settings` 持久化规范化结果后由 `SettingsModal.tsx` 通过 `qc.setQueryData` 即时回显。
- AC-0002：TICK-VALID，re_verified。代码核验确认 `normalize_translation_endpoint` 对未知路径、双斜杠后缀与含 fragment 的地址直接抛出 `UNRECOGNIZED_TRANSLATION_ENDPOINT_PATH_MESSAGE` 而不做猜测补全，在写库与任何网络请求前拒绝保存。
- AC-0003：TICK-VALID，re_verified。代码核验确认 `translation_allow_private_hosts` 默认关闭，关闭状态下 `update_public_settings` 通过局部 `OutboundSecurityPolicy` 校验并抛出不含英文内部术语的可操作中文提示 `PRIVATE_TRANSLATION_ENDPOINT_WRITE_MESSAGE`，不落库且零出站。
- AC-0004：TICK-VALID，re_verified。代码核验确认 `translation_allow_private_hosts` 纳入持久化设置键与 `translation_config_from_settings` 覆盖逻辑，开启后可保存并传给 `urlopen_outbound` 完成本地请求，关闭后 `_validate_endpoint` 与建连期 DNS 校验在零出站前提下返回 HTTP 403 `translation_private_target_blocked` 及中文阻止原因。
- AC-0005：TICK-VALID，re_verified。代码核验确认 `translation_allow_private_hosts` 仅在翻译配置校验、设置写入与 `TranslationService._outbound_policy` 局部生效，全局 `MailCoreConfig.allow_private_hosts` 未被改动，IMAP、远程图片代理与 OAuth/Graph 出站仍维持默认私网拒绝策略。
- AC-0006：TICK-VALID，re_verified。代码核验确认 `SettingsModal.tsx` 将反馈状态与 pending 按 `general`、`translation`、`allowedSenders` 独立隔离并各自渲染单一 `<Status>` 节点，跨卡片操作互不串扰。
- AC-0007：TICK-VALID，trust_prior。审查基于注入上下文与代码实现确认后端 94 项单测与 `socketpair()` 路由集成测试、前端测试/类型/构建/lint 及 OpenAPI 契约检查已在沙盒实跑通过，且完整 PG 容器端到端用例 `test_t114_api_end_to_end_local_endpoint_normalization_toggle_and_fail_closed` 已编写就绪待无 Seatbelt 限制的宿主 Docker 环境最终复核。

coverage = 6 / 7

verdict: PASS
