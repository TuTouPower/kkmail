---
pid: "p118"
slug: "outbound_url_validator_complexity"
status: "closed"
resolution: "resolved"
reason: "在 main 拆分 validate_http_url 为 _parse_url_parts/_validate_url_scheme_and_auth/_validate_url_host_and_port/_enforce_public_host_syntax 并让 validate_remote_url 复用 validate_http_url 与 _STANDARD_SCHEME_PORTS（各函数 McCabe 复杂度 2~7）；t106 相关 7 个单测文件 172 passed, 6 skipped，contract 测试 389 passed, 1 skipped，doc sensitive 检查通过"
fix_ref: "main"
---
# p118 出站 URL 校验函数圈复杂度收敛

- 来源：t106 遗留（review_code f002，minor）
- 内容：`mail_core.net.policy.validate_http_url` 与 `mail_core.security.remote_image_proxy.validate_remote_url` 圈复杂度达到 15+，建议抽取 scheme/userinfo/host-port/私网语法校验子函数或表驱动；行为已由 t106 测试锁定，纯结构收敛，不在 t106 内扩大改动。
- 处理：main；resolution=resolved；reason=在 main 拆分 validate_http_url 为 \_parse_url_parts/\_validate_url_scheme_and_auth/\_validate_url_host_and_port/\_enforce_public_host_syntax 并让 validate_remote_url 复用 validate_http_url 与 \_STANDARD_SCHEME_PORTS（各函数 McCabe 复杂度 2~7）；t106 相关 7 个单测文件 172 passed, 6 skipped，contract 测试 389 passed, 1 skipped，doc sensitive 检查通过
