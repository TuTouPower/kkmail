---
slug: "graph_proxyaddresses_consumer"
created_at: "2026-12-13T06:18:19+08:00"
status: "completed"
sid: "s0001"
---

# Spike report: Graph /me proxyAddresses 个人账号返回行为

## 问题

Microsoft Graph 个人消费者账号（consumers / Outlook.com）调用 `/me?$select=...,proxyAddresses` 时，是静默省略该字段、返回 HTTP 400，还是正常返回？决定静态别名读取必须如何降级才不破坏个人账号授权。

## 成功判据

- 官方文档对 `/me` 默认属性集与 `$select`、`proxyAddresses` 可见性的契约说明；
- 个人账号真实响应形态的公开报告（省略 vs 报错）可交叉印证。

## 尝试

- 查 Microsoft Learn「Get user」与 user 资源文档；
- 查 Microsoft Learn Q&A 两例个人账号 `$select=proxyAddresses,otherMails` 实测报告；
- 查 StackOverflow 54106149 个人账号别名问题被采纳回答。
- 实验记录：`.scratch/t0244_graph_spike.md`。

## 证据

- Microsoft Learn user-get：`/me` 默认仅返回 businessPhones、displayName、givenName、id、jobTitle、mail、mobilePhone、officeLocation、preferredLanguage、surname、userPrincipalName；`proxyAddresses` 仅在 `$select` 时返回，主地址前缀 `SMTP:`、次地址 `smtp:`。
- Microsoft Learn Q&A（2024-10-26）：个人账号 `v1.0/me?$select=otherMails,proxyAddresses` 返回 stock 对象，不含所选字段（HTTP 200 静默省略，非 400）。
- Microsoft Learn Q&A（2024-09-26）：个人 Outlook 账号同类请求响应不含 `proxyAddresses` 与 `otherMails`。
- StackOverflow 54106149 被采纳回答：`proxyAddresses` 仅对 Azure AD 对象返回，个人 Microsoft Account 仅返回默认属性集。
- 官方权限场景表：读取 `otherMails` 需 `User-Mail.ReadWrite.All`，本应用授权范围仅 `User.Read` + `Mail.ReadWrite`。

## 结论

个人消费者账号观测到的失败模式是静默省略字段（200 + 缺字段），未见官方 400 契约；组织账号在 `$select` 下可返回 `proxyAddresses` 的 `smtp:` 条目。实现约束：基础 `/me` 身份核验保持 `$select=id,mail` 不变；`proxyAddresses`/`otherMails` 只作独立可选请求，失败、400、缺字段一律全吞降级为空集，成功时仅采纳 `smtp:`/`SMTP:` 条目并排除主邮箱，绝不阻断授权或收信。

## 是否采纳

- 决定：是
- 理由：结论直接决定 t0244 Graph 双通道的降级边界，个人号与组织号两种响应均已由文档与实测报告覆盖。
- 后续 task：t0244
- 无需后续理由：不适用

## 关联 findings

- d0004
