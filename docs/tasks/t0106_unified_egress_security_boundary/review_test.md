# Task review t106（reviewer_focus: 测试）

- task：`t106_unified_egress_security_boundary`
- spec：`docs/tasks/t106_unified_egress_security_boundary/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：1
- reviewed_at：2026-12-01T01:03:17+08:00

reviewed_scope: e8c9fe63184116e0

## Findings

### t0106_test_f0001 - AC-0004 的 per-attempt 超时配置缺少行为级断言

- 严重度：minor
- 锚点：AC-0004
- 位置：`tests/mail_core/test_net_outbound.py:808`（`test_programmatic_outbound_config_drives_dial_budget`）
- 问题：测试同时注入 `outbound_connect_timeout_s=0.2` 与 `outbound_per_attempt_timeout_s=0.1`，但唯一断言是 TLS 握手总耗时 `< 2.0s`，该值由 connect deadline 0.2s 主导。若拨号器完全忽略 `outbound_per_attempt_timeout_s` 而使用默认 5s，本测试仍然通过，AC-0004「per-attempt 配置经程序化注入后真实改变拨号行为」在仓库测试中没有可失败证据。reviewer 代码走查并用临时脚本确认当前实现确实消费该配置（两次尝试均为 0.05s），但该验证不在测试套件内。
- 建议：增加 fake clock / 多 IP / silent connector 用例，断言每次 `(ip, port)` 拨号超时等于 `min(outbound_per_attempt_timeout_s, remaining)`，参考 `test_net_resilience.py` 中 `test_dual_stack_timeout_priority...` 的断言方式。

### t0106_test_f0002 - 存量 DB 翻译端点“在使用时拒绝”缺少测试

- 严重度：minor
- 锚点：AC-0003
- 位置：`tests/mail_core/test_settings_store.py:227`、`tests/mail_core/test_translation_service.py:339`；`tests/mail_core/test_translation_api.py` 无对应用例
- 问题：设置写入的静态拒绝与“环境端点 + 服务创建”的拒绝均有测试，但 AC-0003/测试策略要求覆盖的“存量 DB 端点在使用时同样拒绝非法目标”没有用例：没有测试直接向 `AppSetting` 写入非法 `translation_endpoint`（绕过 `update_public_settings`，模拟 t106 之前的存量行），再调用 `/api/mail/messages/{id}/translate` 或 `/api/mail/translation/limits`，断言 503 且无出站。若后续删除 `TranslationService` 的构造期校验或 API 的 `TranslationEndpointError` 映射，现有测试不会失败。代码走查显示当前 API 两个端点均捕获该异常，行为应正确，但未被测试锁定。
- 建议：新增 DB-backed 用例：直接插入 `AppSetting(key="translation_endpoint", value="file:///etc/passwd")`，调用翻译接口，断言 503 且 resolver/connector 未被调用。

### t0106_test_f0003 - SVG 集成测试替换了同模块 `validate_remote_url`

- 严重度：minor
- 锚点：AC-0007；测试隔离
- 位置：`tests/mail_core/test_remote_image_proxy.py:483`
- 问题：新测试为让本地 fixture 使用临时端口，`monkeypatch` 了 `mail_core.security.remote_image_proxy.validate_remote_url` 为更宽松的 `validate_http_url`（丢掉标准端口、URL 长度限制）。SVG 拒绝路径仍是真实生产逻辑，且 `validate_remote_url` 有独立测试；但该 fetch 集成测试不再证明 `fetch_safe_remote_image` 调用了真实 URL 校验，若该校验被移除，本测试仍会绿。另 AC-0007 的“SVG 响应 → 415”没有单条端到端测试：证据由本测试（抛出 `UnsupportedImageFormatError`）与既有 API 测试（mock `fetch_safe_remote_image` 断言 415）拼合。经调查这不影响 AC-0007 的 SVG 行为断言，不按危险 mock 处理，但属于测试隔离弱点。
- 建议：URL 使用标准端口并由 `_default_connector` 路由到临时端口 fixture（保持真实 `validate_remote_url`），或至少为端口绕过加显式说明；可选增加 local server + API 的 SVG→415 端到端用例。

### t0106_test_f0004 - SOCKS5 “校验全部解析地址”缺少混合 DNS 用例

- 严重度：minor
- 锚点：AC-0002
- 位置：`tests/mail_core/test_net_resilience.py:177`（`test_plain_socks5_resolves_locally_validates_all_ips_and_connects_by_ip`）
- 问题：直连的混合 DNS（public + private）拒绝已有测试（`tests/mail_core/test_net_outbound.py:246`），但 SOCKS5 路径只有单 private IP 拒绝与单 public IP 成功两个 fixture。若实现退化为只校验首个解析地址，这两个单 IP 用例仍会通过，AC-0002「SOCKS5 校验全部解析地址」没有被可失败测试锁定。
- 建议：增加 resolver 返回 `["8.8.8.8", "192.168.1.50"]` 的 SOCKS5 用例，断言 `NetworkSecurityError` 且代理未被拨号。

### t0106_test_f0005 - 新测试依赖 `allow_private_hosts` 默认值但环境未隔离

- 严重度：minor
- 锚点：AC-0004；测试 hermeticity
- 位置：`tests/conftest.py:15`（autouse `_isolate_outbound_network_state` 删除列表）、`tests/mail_core/test_net_outbound.py:684`
- 问题：新测试 `test_gateway_rejects_non_http_schemes_and_private_direct_targets` 与 `test_update_settings_rejects_invalid_translation_endpoint` 依赖 `allow_private_hosts=False`，但 autouse fixture 未删除 `MAIL_CORE_ALLOW_PRIVATE_HOSTS`。实测 `MAIL_CORE_ALLOW_PRIVATE_HOSTS=1` 下前者直接失败（`AttributeError: 'NoneType' object has no attribute 'sendall'`），说明该测试不 hermetic；CI 干净环境不会暴露，但开发者本机或 `.env.test` 该类变量可致假失败/假通过。
- 建议：把 `MAIL_CORE_ALLOW_PRIVATE_HOSTS` 加入 autouse 环境清理列表（配合 `reset_config()`），或在依赖默认策略的新测试内显式 `monkeypatch.delenv(..., raising=False)`。

## 结论

- 前轮 finding 复核：首轮，无前轮 finding。
- 改测方向复核：无迁就实现的改测。既有 OAuth/翻译测试从 `urllib.request.urlopen` 注入迁移到生产网关调用点注入；SVG 分类期望翻转由 AC-0007 规格变更驱动；远程图片 SSRF 断言仅错误文本随统一网关更新，拒绝语义与错误类别不变。
- 危险模式扫描：未发现恒真断言、删除/注释断言、新增 `.skip`/`.only`、弱化断言、条件跳过或阈值掩盖。删除的 `test_remote_image_proxy.py` 中 SVG 静态扫描与 `_connect_with_fallback` 用例属合法删除：对应生产函数已按规格删除（SVG 全拒、图片改用统一网关），拨号预算语义由 dialer 层 `test_dual_stack_timeout_priority...` 等测试接续覆盖。
- 本轮新发现：5 条，均为 minor。
- 未进表的提示：
    - `docs/blueprint/decisions/20261130_single_egress_security_boundary.md` 仍为未跟踪文件，未执行 `git add -N`，因此不出现在 `git diff`；reviewer 已直接读取，且当前 review scope 指纹包含该文件，但 finalization 前应补 intent-to-add。
    - 修改后的 `tests/mail_core/test_microsoft_oauth.py::test_microsoft_electron_dynamic_localhost_and_cookie_free_callback_pg` 仍受既有 `KKMAIL_TEST_ELECTRON=1` 条件跳过，常规门禁不会执行该改动；合入前建议在 Electron 集成模式下跑一次。
    - `test_net_modules_do_not_read_os_environ_directly` 只匹配字面量 `os.environ`/`import os`，无法捕获 `from os import environ` 形式；当前源码已人工 grep 确认无直读，护栏本身可再加固（可选，不进 finding）。
    - AC-0008 的完整 PG 证据来自工作区已完成 run 的 junit（`2541 tests, 0 failures/errors, 2 skipped`，run 起始晚于全部源码/测试 mtime）；本轮定向复跑 141 passed/6 skipped（unit 模式）、模板 contract 389 passed/1 skipped、敏感扫描 0 违规；前端/桌面/E2E 部分未在本轮重跑，依赖 `progress.md` 记录。
- 总体判断：未发现 critical/important；AC 主路径有真实、可失败测试支撑，定向与既有全量证据一致，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_gateway_rejects_non_http_schemes_and_private_direct_targets`（file/ftp/gopher/userinfo 拒绝且 `dialed == []`）、`test_all_http_call_sites_use_the_unified_gateway` 源码护栏、`test_remote_image_proxy_direct_http_https_and_ssrf_with_proxy_env`（设置 `HTTPS_PROXY`/`MAIL_CORE_OUTBOUND_PROXY` 时 `proxy.requests == []`、`socks.connects == []`）通过。
- AC-0002：TICK-VALID，re_verified。直连混合 IP、SOCKS5 本地解析真实 IMAP 通路、CONNECT/SOCKS5h 在 `require_local_address_validation` 下 fail-closed、非规范数字 IPv4 直连与三种代理 scheme 拒绝均有可失败测试。
- AC-0003：TICK-VALID，re_verified。`update_public_settings` 静态拒绝、`TranslationService` 构造拒绝、非法环境端点无 DNS 出站均有测试；存量 DB 端点使用端拒绝见 minor f002，代码走查确认 API 已映射 503。
- AC-0004：TICK-VALID，re_verified。配置字段解析、connect timeout 真实约束拨号、代理优先级参数化矩阵、`MAIL_CORE_PROXY_ALLOW_CIDRS` 策略消费与 net 模块无 `os.environ` 直读均有测试；per-attempt 行为级缺口见 minor f001。
- AC-0005：TICK-VALID，re_verified。`test_dialed_imap_ssl_default_context_verifies_chain_and_hostname` 覆盖受信匹配成功、受信名称不符失败、非受信自签失败三种对照。
- AC-0006：TICK-VALID，re_verified。`test_tls_bridge_write_timeout_closes_both_sides_without_leaks` 与 `test_tls_bridge_inner_and_outer_eof_close_both_sides` 覆盖写侧超时、内侧/外侧 EOF、重复关闭、线程与 fd 计数回落。
- AC-0007：TICK-VALID，re_verified。`detect_safe_image_mime` 对 SVG 返回 None、真实本地 SVG 响应在 `fetch_safe_remote_image` 抛出 `UnsupportedImageFormatError`、既有 API 测试断言 415；`docs/specs/inbox_ui_and_search.md` 的 MIME 列表已移除 SVG 并改为全拒。
- AC-0008：TICK-VALID，trust_prior。依赖工作区 junit 全量 PG 结果（2541 tests/0 failures/2 skipped，run 覆盖当前源码与测试 mtime）及本轮定向复跑（141 passed/6 skipped）、模板 contract（389 passed/1 skipped）、敏感扫描（0 违规）；前端/桌面/E2E 与 Electron 门禁未在本轮独立重跑，依赖 `progress.md` 记录。
- AC-0009：TICK-VALID，re_verified。`test_redirect_hops_are_revalidated_and_cross_origin_authorization_is_stripped`、`test_redirect_to_illegal_target_does_not_reach_final_connection`（三种非法跳仅首跳拨号）、`test_https_to_http_redirect_downgrade_is_rejected`、`test_redirect_re_resolves_proxy_and_no_proxy_per_hop` 通过。
- AC-0010：TICK-VALID，re_verified。`test_static_valid_endpoint_resolving_private_is_blocked_before_dial` 断言 `TranslationTargetBlocked` 且 `dialed == []`，并验证其与 `TranslationEndpointError` 类型可区分；静态非法端点由 f002 所列测试覆盖。

coverage = 9 / 10

verdict: PASS

## Round 2 (2026-12-01T03:13:40+08:00)

reviewed_scope: 63260e6bd8293f7a

### Round 1 finding 复核

- `t0106_test_f0001`：已消除。`tests/mail_core/test_net_outbound.py:825` 新增 `test_programmatic_per_attempt_timeout_bounds_each_ip_attempt`，用三个解析地址断言每次拨号传入的 timeout 均为配置值 0.75；本轮定向运行通过。
- `t0106_test_f0002`：已消除。`tests/mail_core/test_translation_api.py:214` 新增 DB-backed `test_stored_invalid_translation_endpoint_is_rejected_at_use_without_outbound`：直接写入 `AppSetting(key="translation_endpoint", value="file:///etc/passwd")` 后调用 translate 与 limits，断言两者均 503 且 `getaddrinfo`/`_default_connector` 守卫未触发；该用例在 unit 模式跳过，断言与 API 异常映射代码已核查。
- `t0106_test_f0003`：已消除。`tests/mail_core/test_remote_image_proxy.py:471` 的 `test_svg_response_is_rejected_with_415_semantics` 不再替换 `validate_remote_url`，改用标准 80 端口 + `_default_connector` 路由到本地 fixture，走真实 URL 校验与真实 `fetch_safe_remote_image`，SVG 响应由真实 payload 触发 `UnsupportedImageFormatError`；API 的 415 映射仍由既有 mock 测试覆盖。
- `t0106_test_f0004`：已消除。`tests/mail_core/test_net_resilience.py:203` 新增 `test_plain_socks5_rejects_mixed_dns_before_dialing_proxy`，resolver 同时返回 public 与 private 地址，断言 `NetworkSecurityError` 且 SOCKS 代理未被拨号；本轮定向运行通过。
- `t0106_test_f0005`：已消除。`tests/conftest.py:38` 已将 `MAIL_CORE_ALLOW_PRIVATE_HOSTS` 纳入 autouse 清理列表；`MAIL_CORE_ALLOW_PRIVATE_HOSTS=1` 的串扰场景不再污染默认策略测试。

|finding_id|severity|Round 2 状态|证据|
|---|---|---|---|
|t0106_test_f0001|minor|已消除|`test_programmatic_per_attempt_timeout_bounds_each_ip_attempt` 断言三次拨号 timeout 均为 0.75|
|t0106_test_f0002|minor|已消除|`test_stored_invalid_translation_endpoint_is_rejected_at_use_without_outbound` 断言 translate/limits 均 503 且零出站|
|t0106_test_f0003|minor|已消除|SVG 集成测试改用真实 `validate_remote_url` 与标准 80 端口路由，无 `validate_remote_url` 替换|
|t0106_test_f0004|minor|已消除|`test_plain_socks5_rejects_mixed_dns_before_dialing_proxy` 覆盖混合 public/private 解析并断言代理未拨号|
|t0106_test_f0005|minor|已消除|autouse 环境清理加入 `MAIL_CORE_ALLOW_PRIVATE_HOSTS`|
|本轮新增|0|无|无新 finding|

### 本轮新发现

无。本轮未发现新的恒真断言、删/反转断言、测试跳过、mock 被测逻辑、阈值掩盖或条件弱化断言；前轮 5 条 minor 均以新增测试或测试隔离开口修复，没有把旧断言改成迁就实现的预期。

### 改测方向复核

无迁就实现的改测。f001 与 f004 为新增失败路径测试，f002 为新增 DB-backed 使用端测试，f003 为移除宽松 URL 校验替身，f005 为测试环境隔离；均未把旧测试预期改成当前实现输出。

未进表提示：`test_svg_response_is_rejected_with_415_semantics` 在 fetch 层断言 `UnsupportedImageFormatError`，API 的 415 映射仍由既有 mock 测试覆盖；若要单条端到端 415 用例属可选覆盖扩展，不计 finding。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_gateway_rejects_non_http_schemes_and_private_direct_targets` 覆盖 file/ftp/gopher/userinfo/私网直连且 `dialed == []`；`test_all_http_call_sites_use_the_unified_gateway` 扫描调用点；`test_remote_image_proxy_direct_http_https_and_ssrf_with_proxy_env` 断言代理请求/连接为空；定向网络套件通过。
- AC-0002：TICK-VALID，re_verified。`test_remote_resolution_proxy_fails_closed_when_local_validation_required` 覆盖 http/https/socks5h；`test_non_canonical_numeric_ipv4_rejected_for_direct_and_proxy` 覆盖直连与三种代理；`test_plain_socks5_rejects_mixed_dns_before_dialing_proxy` 覆盖 SOCKS5 全地址校验；CONNECT/HTTPS/SOCKS5h 真实 IMAP 通路在 `test_imap_sync_and_idle_via_http_https_and_socks5h_proxies` 覆盖。
- AC-0003：TICK-VALID，re_verified。`test_update_settings_rejects_invalid_translation_endpoint`、`test_translation_enabled_rejects_invalid_endpoint_at_startup`、`test_service_creation_rejects_static_invalid_endpoint`、`test_invalid_environment_endpoint_fails_at_use_without_outbound` 覆盖静态拒绝；`test_stored_invalid_translation_endpoint_is_rejected_at_use_without_outbound` 覆盖存量 DB 端点使用端 503 且零出站（该 DB 用例本轮未单独执行，代码与断言已核查）。
- AC-0004：TICK-VALID，re_verified。`test_programmatic_per_attempt_timeout_bounds_each_ip_attempt` 与 `test_programmatic_outbound_config_drives_dial_budget` 验证程序化超时；`test_proxy_precedence_matrix`、`test_proxy_precedence_and_no_proxy_from_programmatic_config`、`test_proxy_allow_cidrs_config_feeds_policy` 覆盖代理优先级与 CIDR；`test_net_modules_do_not_read_os_environ_directly` 覆盖 net 层不直读环境变量。
- AC-0005：TICK-VALID，re_verified。`test_dialed_imap_ssl_default_context_verifies_chain_and_hostname` 三种对照分别使用受信匹配证书、受信但名称不符证书（`other.test` 证书 + `imap.verify.test` 主机）与非受信自签证书；本轮定向运行通过，复现 `verify_message` 为 Hostname mismatch 与 self-signed certificate。
- AC-0006：TICK-VALID，re_verified。`test_tls_bridge_write_timeout_closes_both_sides_without_leaks` 与 `test_tls_bridge_inner_and_outer_eof_close_both_sides` 覆盖写侧超时、内侧/外侧 EOF、重复关闭、桥线程退出与 fd 计数回落；定向运行通过。
- AC-0007：TICK-VALID，re_verified。`test_detect_safe_image_mime` 对 SVG 返回 None；`test_svg_response_is_rejected_with_415_semantics` 对真实 SVG 响应抛 `UnsupportedImageFormatError`；既有 API 测试断言 `UnsupportedImageFormatError` 映射 415；`docs/specs/inbox_ui_and_search.md` 的 MIME 列表已移除 SVG 并改为全拒。
- AC-0008：TICK-VALID，trust_prior。依赖前次完整 PG junit（2541 tests，0 failures/errors，2 skipped）与 `progress.md` 记录的完整门禁；本轮独立复跑定向网络/翻译/设置相关用例（129 passed，6 skipped），完整 PG 当前无独立完成证据。
- AC-0009：TICK-VALID，re_verified。`test_redirect_hops_are_revalidated_and_cross_origin_authorization_is_stripped` 覆盖同源保留/跨源剥离 Authorization；`test_redirect_to_illegal_target_does_not_reach_final_connection` 覆盖三种非法后续跳且仅首跳拨号；`test_https_to_http_redirect_downgrade_is_rejected` 覆盖降级拒绝；`test_redirect_re_resolves_proxy_and_no_proxy_per_hop` 覆盖逐跳代理/NO_PROXY 重算。
- AC-0010：TICK-VALID，re_verified。`test_static_valid_endpoint_resolving_private_is_blocked_before_dial` 断言静态合法端点解析到私网后抛 `TranslationTargetBlocked`、`dialed == []`，并与 `TranslationEndpointError` 类型区分；本轮定向运行通过。

coverage = 9 / 10

verdict: PASS
