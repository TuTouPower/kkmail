# Task review t106（reviewer_focus: 代码）

- task：`t106_unified_egress_security_boundary`
- spec：`docs/tasks/t106_unified_egress_security_boundary/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：1
- reviewed_at：2026-12-01T02:03:30+08:00

reviewed_scope: e8c9fe63184116e0

## Findings

### t0106_code_f0001 - active blueprint 仍声明 SVG 经静态扫描后放行

- 严重度：minor
- 锚点：AC-0007；task「Finalization 时更新的 blueprint」
- 位置：`docs/blueprint/architecture.md:180`、`docs/blueprint/conventions.md:248`
- 问题：实现已按 t106 将 SVG 从 `SUPPORTED_IMAGE_MIMES` 移除、删除 `validate_svg_payload`/`MAX_SVG_BYTES`，`detect_safe_image_mime` 对 SVG 返回 `None`（415）；active spec `docs/specs/inbox_ui_and_search.md:112` 已同步为“所有 SVG 响应一律 415”。但上述两处 active blueprint 仍写“SVG 仅在静态安全扫描通过后放行（≤64 KiB）”，与实现和 active spec 直接矛盾，也遗漏了 task 要求的 conventions 基线“SVG 一律 415”。
- 建议：将两处改为“SVG 一律 415，服务端不做静态扫描放行”；conventions 第十二节与第十三节第 5 条保持一致。

### t0106_code_f0002 - 新增/增长的 URL 校验函数圈复杂度达到 minor 阈值

- 严重度：minor
- 锚点：复杂度标准；无行为缺陷
- 位置：`src/mail_core/net/policy.py:229`（`validate_http_url`，手算近似 McCabe ≈16）、`src/mail_core/security/remote_image_proxy.py:77`（`validate_remote_url`，≈15，基线 ≈13）
- 问题：`validate_http_url` 为本 task 新建函数，集中承担 scheme、userinfo、host、port、私网语法、数字 IPv4 规范化和 payload 解析多重独立分支，CCA 达到 ≥15；`validate_remote_url` 本 task 又增加分支至 ≥15。未观察到由此产生的行为缺陷，但后续新增校验容易漏分支。
- 建议：抽取 `_validate_scheme`、`_validate_userinfo`、`_validate_host_port`、`_reject_private_syntax` 等单一职责子函数，或使用表驱动校验；无需为复杂度本身引入兼容层。

### t0106_code_f0003 - 远程图片初始 URL 非法端口未转为安全错误，API 返回 500

- 严重度：minor
- 锚点：行为缺陷（错误映射）；既有缺陷，本次重写未修
- 位置：`src/mail_core/security/remote_image_proxy.py:100`、`src/mail_core/api/mail.py:1106`
- 问题：邮件 HTML 中的 `http://example.com:99999/x.png` 可被 `normalize_remote_image_url` 接受并签发 token；`fetch_safe_remote_image` 首行调用 `validate_remote_url`，其中 `parts.port` 直接访问在 `urlsplit` 的 try 之外，`http://...:99999` 会抛原生 `ValueError("Port out of range 0-65535")`。该异常未命中 `SSRFSecurityError`/`UnsupportedImageFormatError` 等分支，最终落到 API 的 `except Exception` 返回 500，而契约期望非法目标为 400。旧实现同样存在此路径；本次重写 `validate_remote_url` 时未一并收口。
- 建议：把 `parts.port` 访问放入 `try/except ValueError`，转为 `SSRFSecurityError`；或在 `fetch_safe_remote_image` 初始校验处统一映射为 `SSRFSecurityError`。

### t0106_code_f0004 - 翻译目标被安全策略拒绝时 API 502 回显内部解析 IP

- 严重度：minor
- 锚点：安全/可观测性（错误信息泄漏内部细节）；AC-0010
- 位置：`src/mail_core/translation/service.py:261`、`src/mail_core/api/mail.py:683`
- 问题：存量 DB/环境端点静态合法但解析到私网时，`OutboundSecurityPolicy.validate_resolved_ips` 的 `NetworkSecurityError` 文本包含“resolved to private or loopback address: <IP>”，`TranslationService.translate` 将其拼进 `TranslationTargetBlocked`，`api_translate_message` 对该异常以 502 返回 `str(exc)`，响应体因此暴露服务端 DNS 解析出的内部地址。AC-0010 只要求两类错误可区分，并未要求回显解析细节。
- 建议：对外返回固定安全文案（例如“translation endpoint resolved to a disallowed address”），继续保留 `TranslationTargetBlocked` 与 `TranslationEndpointError` 的类型/状态码区分；完整解析信息只进受控日志（若需要）。

## 结论

- 前轮 finding 复核：无（Round 1）。
- 本轮新发现：4 条，均为 minor；其中 f003 属既有边界缺陷，f004 属错误信息收口问题，均不阻断。
- 未进表的提示：
    - 文件过大（仅提示，不进 finding 表）：`src/mail_core/api/mail.py` 1122 行（base 1118，+4）；`src/mail_core/net/dialer.py` 450 行（base 447，+3）；`tests/mail_core/test_net_outbound.py` 1189 行（base 668，+521）。
    - 圈复杂度 ≥10（仅提示）：`validate_http_url` 16、`validate_remote_url` 15、`fetch_safe_remote_image` 15（基线 41，已显著下降）、`connect_ips_with_fallback` 14、`load_config` 14、`dial_stream` 13、`_socks5_negotiate_auth` 13、`translate` 12、`is_restricted_ip` 11、`_validate` 10。f002 已覆盖新增/增长至 ≥15 的两项。
    - 零引用导出（仅提示）：`allowed_cidrs_from_config`（`src/mail_core/net/policy.py:62`）无调用方；`security/remote_image_proxy.is_safe_ip` 仅测试使用；`src/mail_core/providers/host_security.py:16` 的 `private_hosts_allowed` 导入未使用（既有）。
    - 既有资源收口观察：`fetch_safe_remote_image` 的 `_bounded_stream` 在消费者于首个 `yield` 后立即关闭生成器时不会进入 `finally`，HEAD 路由也不消费流，upstream response 要到 GC 才关闭；`urlopen_outbound` 对 `HTTPError` 的 `fp` 无显式 close。两处均为既有模式，当前未观测到行为错误。
- 总体判断：PASS；无未解决 critical/important，实现满足契约区 AC，minor 由实施方在 `progress.md` 处置表登记。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_gateway_rejects_non_http_schemes_and_private_direct_targets` 覆盖 file/ftp/gopher、127.0.0.1、`file://`; `test_all_http_call_sites_use_the_unified_gateway` 与源码 grep 确认 OAuth/翻译/Graph/图片均走 `urlopen_outbound`；图片在设置代理环境变量时仍零代理请求。
- AC-0002：TICK-VALID，re_verified。`test_non_canonical_numeric_ipv4_rejected_for_direct_and_proxy` 覆盖直连与 http/socks5/socks5h；`test_remote_resolution_proxy_fails_closed_when_local_validation_required` 覆盖 CONNECT/SOCKS5h fail-closed；`test_plain_socks5_resolves_locally_validates_all_ips_and_connects_by_ip` 覆盖 SOCKS5 本地解析。
- AC-0003：TICK-VALID，re_verified。`test_update_settings_rejects_invalid_translation_endpoint`、`test_service_creation_rejects_static_invalid_endpoint`、`test_invalid_environment_endpoint_fails_at_use_without_outbound` 验证写入/创建/使用三处静态拒绝且无拨号；配置测试覆盖 `file://`、userinfo、非法端口。
- AC-0004：TICK-VALID，re_verified。`test_programmatic_outbound_config_drives_dial_budget` 验证注入超时真实生效；`test_net_modules_do_not_read_os_environ_directly` 守护 net 层无 env 直读；`test_proxy_precedence_matrix` 与 `test_proxy_allow_cidrs_config_feeds_policy` 覆盖账号 explicit、核心/标准代理、NO_PROXY、direct 与 CIDR。
- AC-0005：TICK-VALID，re_verified。`test_dialed_imap_ssl_default_context_verifies_chain_and_hostname` 三种对照：受信且名称匹配成功、受信但名称不符失败、非受信自签失败。
- AC-0006：TICK-VALID，re_verified。`test_tls_bridge_write_timeout_closes_both_sides_without_leaks` 覆盖代理停止读取后泵线程有界退出与双侧关闭；`test_tls_bridge_inner_and_outer_eof_close_both_sides` 覆盖内侧/外侧 EOF，重复 close 后线程与 fd 计数不增长。
- AC-0007：TICK-VALID，re_verified。`SUPPORTED_IMAGE_MIMES` 不再含 SVG，`validate_svg_payload`/`MAX_SVG_BYTES` 已删除；`test_detect_safe_image_mime` 与 `test_svg_response_is_rejected_with_415_semantics` 验证 SVG 不分类并走 415；active spec MIME/415 已同步（f001 的 blueprint 残留不影响该 AC 的实现层）。
- AC-0008：TICK-VALID，re_verified。`scripts/run-mail-core-tests.sh run` → 2539 passed, 2 skipped；t106 定向网络/图片/翻译/设置/配置测试 141 passed, 6 skipped；test_cmd（模板 389 passed/1 skipped、前端 661 passed、tsc、build、桌面、敏感扫描 0 违规）与 blackbox E2E 29 passed 均复跑通过。
- AC-0009：TICK-VALID，re_verified。`test_redirect_hops_are_revalidated_and_cross_origin_authorization_is_stripped`、`test_redirect_to_illegal_target_does_not_reach_final_connection`、`test_https_to_http_redirect_downgrade_is_rejected`、`test_redirect_re_resolves_proxy_and_no_proxy_per_hop` 覆盖逐跳 scheme/host/port/代理/策略、跨源 Authorization 剥离与非法后续跳不建连。
- AC-0010：TICK-VALID，re_verified。`test_static_valid_endpoint_resolving_private_is_blocked_before_dial` 验证静态合法但解析到私网时返回 `TranslationTargetBlocked`、无拨号；`test_invalid_environment_endpoint_fails_at_use_without_outbound` 验证静态错误路径；两类异常类型可区分。

coverage = 10 / 10

verdict: PASS

## Round 2 (2026-12-01T03:53:08+08:00)

reviewed_scope: 63260e6bd8293f7a

### 前轮 finding 复核

|finding_id|Round 1 严重度|复核结论|证据|
|---|---|---|---|
|t0106_code_f0001|minor|已消除|`docs/blueprint/architecture.md:180`、`docs/blueprint/conventions.md:248,266` 已改为“所有 SVG 响应一律 415，不保留静态扫描放行”；active spec `docs/specs/inbox_ui_and_search.md:112` 一致|
|t0106_code_f0002|minor|仍存在（已转 follow-up p118）|`src/mail_core/net/policy.py:229` `validate_http_url` 复杂度未降；`docs/pending/p118_outbound_url_validator_complexity.md` status=todo 已登记，minor 不阻断|
|t0106_code_f0003|minor|已消除|`src/mail_core/security/remote_image_proxy.py:100-103` 将 `parts.port` 的 `ValueError` 转为 `SSRFSecurityError("invalid URL port...")`，`src/mail_core/api/mail.py:1096-1097` 映射 400；`test_validate_remote_url_rejects_out_of_range_port_as_security_error` 复跑通过|
|t0106_code_f0004|minor|已消除|`src/mail_core/translation/service.py:260-261` 改为固定文案 `translation service target is not allowed` 且 `from None`，不再拼接解析 IP；API 对 `TranslationServiceUnavailable` 返回 502（`src/mail_core/api/mail.py:683`）|

### 本轮新发现

无。

### 结论

- 前轮 finding 复核：f001、f003、f004 已消除；f002 仍存在但为 minor，已转 `p118`。
- 本轮新发现：0 条。
- 未进表的提示：
    - 文件过大（仅提示，不进 finding 表）：`src/mail_core/api/mail.py` 1122 行（base 1118）；`src/mail_core/net/dialer.py` 450 行（base 447）；`tests/mail_core/test_net_outbound.py` 1218 行（base 668，本 task 净增 550）。本轮修复未继续堆大 `api/mail.py`。
    - 圈复杂度 ≥10（仅提示）：`validate_http_url` 16、`validate_remote_url` 15、`fetch_safe_remote_image` 15、`connect_ips_with_fallback` 14、`load_config` 14、`dial_stream` 13、`_socks5_negotiate_auth` 13、`translate` 12、`is_restricted_ip` 11、`_validate` 10；≥15 的新增/增长项已由 f002/p118 覆盖。
    - 零引用/低引用导出（仅提示）：`allowed_cidrs_from_config`（`src/mail_core/net/policy.py:62`）无生产调用方；`security/remote_image_proxy.is_safe_ip` 仅测试使用。
    - 设计观察（不进 finding）：`validate_remote_url` 现在同时承担本地 URL 规则与 `OutboundSecurityPolicy.from_config()` 全局策略校验（`src/mail_core/security/remote_image_proxy.py:110-113`），与 `fetch_safe_remote_image` 显式传入的同源 policy 重复；当前无行为分叉，若未来允许注入不同 policy 需收敛为单一来源。
    - 既有资源收口观察（未变）：HEAD 路由不消费流（`src/mail_core/api/mail.py:1117-1119`）与 `urlopen_outbound` 对 `HTTPError` 的 `fp` 无显式 close，仍为既有模式。
- 总体判断：PASS；前轮 blocker 均为 minor 且已消除或转办，本轮无未解决 critical/important。
- 系统性 follow-up：f002 已转 `p118_outbound_url_validator_complexity`（todo，不阻断）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_gateway_rejects_non_http_schemes_and_private_direct_targets`、`test_all_http_call_sites_use_the_unified_gateway`、`test_remote_image_proxy_direct_http_https_and_ssrf_with_proxy_env` 复跑通过；源码 grep 确认 OAuth/翻译/Graph/图片仅经 `urlopen_outbound`，图片传 `proxy_mode="direct"`。
- AC-0002：TICK-VALID，re_verified。`test_non_canonical_numeric_ipv4_rejected_for_direct_and_proxy`、`test_remote_resolution_proxy_fails_closed_when_local_validation_required`、`test_plain_socks5_resolves_locally_validates_all_ips_and_connects_by_ip`、`test_plain_socks5_rejects_mixed_dns_before_dialing_proxy` 复跑通过。
- AC-0003：TICK-VALID，re_verified。`test_update_settings_rejects_invalid_translation_endpoint`（unit）与 `test_service_creation_rejects_static_invalid_endpoint` 复跑通过；定向 PG 复跑含 `test_stored_invalid_translation_endpoint_is_rejected_at_use_without_outbound`（503 且断言零拨号）。
- AC-0004：TICK-VALID，re_verified。`test_programmatic_outbound_config_drives_dial_budget`、`test_programmatic_per_attempt_timeout_bounds_each_ip_attempt`、`test_net_modules_do_not_read_os_environ_directly`、`test_proxy_precedence_and_no_proxy_from_programmatic_config`、`test_proxy_allow_cidrs_config_feeds_policy` 复跑通过。
- AC-0005：TICK-VALID，re_verified。`test_dialed_imap_ssl_default_context_verifies_chain_and_hostname` 覆盖受信且名称匹配成功、受信但名称不符失败、非受信自签失败，复跑通过。
- AC-0006：TICK-VALID，re_verified。`test_tls_bridge_write_timeout_closes_both_sides_without_leaks`、`test_tls_bridge_inner_and_outer_eof_close_both_sides` 覆盖停止读取、双侧 EOF、重复关闭，复跑通过。
- AC-0007：TICK-VALID，re_verified。`test_detect_safe_image_mime` 与 `test_svg_response_is_rejected_with_415_semantics` 复跑通过；`SUPPORTED_IMAGE_MIMES` 不再含 SVG，`validate_svg_payload`/`MAX_SVG_BYTES` 已删除；active spec 已同步。
- AC-0008：TICK-VALID，trust_prior。本轮独立复验：`unit` 全量 1869 passed/676 skipped、定向 PG 子集 171 passed、敏感文档扫描 0 违规；完整 full PG 套件两次尝试受共享测试 PG 会话与其他 worktree 并发运行干扰未完成，full 套件结果依赖实施侧 2539 passed/2 skipped 及 Round 1 复跑证据。
- AC-0009：TICK-VALID，re_verified。`test_redirect_hops_are_revalidated_and_cross_origin_authorization_is_stripped`、`test_redirect_to_illegal_target_does_not_reach_final_connection`、`test_https_to_http_redirect_downgrade_is_rejected`、`test_redirect_re_resolves_proxy_and_no_proxy_per_hop` 复跑通过。
- AC-0010：TICK-VALID，re_verified。`test_static_valid_endpoint_resolving_private_is_blocked_before_dial` 断言 `TranslationTargetBlocked` 且零拨号、可与 `TranslationEndpointError` 区分；定向 PG 复验使用端 503/零拨号。

coverage = 9 / 10

verdict: PASS
