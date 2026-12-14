---
tid: "t0202"
slug: "sync_migration_orphan_link_assertion"
title: "t082 迁移清理悬挂关联缺可执行断言"
kind: "bug"
created_at: "2026-11-22T16:07:58+08:00"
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
note: "新增临时库迁移专项测试：在 0002 注入 job_id=NULL 关联，升级到 head 后断言关联清除、目标 failed/sync_incomplete、请求 failed（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=新增临时库迁移专项测试：在 0002 注入 job_id=NULL 关联，升级到 head 后断言关联清除、目标 failed/sync_incomplete、请求 failed；临时变更清理 SQL 可稳定复现失败；迁移专项 13 passed，test_cmd 全通过
- 迁移来源：原 p084

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：新增临时库迁移专项测试：在 0002 注入 job_id=NULL 关联，升级到 head 后断言关联清除、目标 failed/sync_incomplete、请求 failed（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p084` 已闭环（resolved）：新增临时库迁移专项测试：在 0002 注入 job_id=NULL 关联，升级到 head 后断言关联清除、目标 failed/sync_incomplete、请求 failed（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p084 迁移
