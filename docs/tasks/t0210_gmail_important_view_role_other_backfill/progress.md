---
tid: "t0210"
slug: "gmail_important_view_role_other_backfill"
title: "回填把 role=other 的 Gmail Important 视图误判为不存在"
kind: "bug"
created_at: "2026-11-23T22:29:02+08:00"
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
note: "\\_important_view_id 改为按 kind=view 且 role=important 或精确 remote_id 识别，新增 role=other 生产形态 PG 用例（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=\_important_view_id 改为按 kind=view 且 role=important 或精确 remote_id 识别，新增 role=other 生产形态 PG 用例；定向 PG 22 passed、unit 1694 passed
- 迁移来源：原 p092

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：\_important_view_id 改为按 kind=view 且 role=important 或精确 remote_id 识别，新增 role=other 生产形态 PG 用例（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p092` 已闭环（resolved）：\_important_view_id 改为按 kind=view 且 role=important 或精确 remote_id 识别，新增 role=other 生产形态 PG 用例（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p092 迁移
