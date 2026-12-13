---
did: "d0004"
slug: "graph_proxyaddresses_consumer_omission"
created_at: "2026-12-13T06:18:20+08:00"
---
# d0004 Graph 个人账号 /me 静默省略 proxyAddresses，静态别名只能可选降级读取

- 来源：s0001 spike
- 结论：个人消费者账号对 `/me?$select=proxyAddresses,otherMails` 返回 200 但静默省略字段（非 400）；组织账号需 `$select` 才返回 `proxyAddresses` 的 `smtp:` 条目；`otherMails` 另需 `User-Mail.ReadWrite.All`。
- 证据：Microsoft Learn user-get 与 user 资源文档；Microsoft Learn Q&A 2024-10-26、2024-09-26 个人账号实测报告；StackOverflow 54106149 被采纳回答；详见 docs/spikes/s0001_graph_proxyaddresses_consumer/report.md。
- 影响：t0244 Graph 静态别名读取必须保持基础 `/me` 核验不变、扩展字段独立可选全吞降级，禁止把 proxyAddresses 加入必需 $select。
- 现状：有效
