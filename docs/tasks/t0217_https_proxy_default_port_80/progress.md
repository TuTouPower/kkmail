---
tid: "t0217"
slug: "https_proxy_default_port_80"
title: "HTTPS 代理默认端口被 HTTPConnection 覆盖为 80 导致 Graph 请求失败"
kind: "bug"
created_at: "2026-11-26T10:57:09+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "新增 \\_DialedHTTPSConnection 并按 TLS 对齐 default_port=443，修复无显式端口 HTTPS 经代理错拨 80（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=新增 \_DialedHTTPSConnection 并按 TLS 对齐 default_port=443，修复无显式端口 HTTPS 经代理错拨 80；补齐代理默认端口与 Host 头回归测试；PG 专项 162 passed、前端/桌面端/E2E 25 passed 与 389 contract 全通过
- 迁移来源：原 p099

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：新增 \_DialedHTTPSConnection 并按 TLS 对齐 default_port=443，修复无显式端口 HTTPS 经代理错拨 80（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p099` 已闭环（resolved）：新增 \_DialedHTTPSConnection 并按 TLS 对齐 default_port=443，修复无显式端口 HTTPS 经代理错拨 80（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p099 迁移
