---
pid: "p118"
slug: "outbound_url_validator_complexity"
status: "todo"
---
# p118 出站 URL 校验函数圈复杂度收敛

- 来源：t106 遗留（review_code f002，minor）
- 内容：`mail_core.net.policy.validate_http_url` 与 `mail_core.security.remote_image_proxy.validate_remote_url` 圈复杂度达到 15+，建议抽取 scheme/userinfo/host-port/私网语法校验子函数或表驱动；行为已由 t106 测试锁定，纯结构收敛，不在 t106 内扩大改动。
- 处理：未开
