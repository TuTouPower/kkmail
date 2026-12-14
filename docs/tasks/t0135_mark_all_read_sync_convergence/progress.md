---
tid: "t0135"
slug: "mark_all_read_sync_convergence"
title: "全部已读写回仅执行首批且旧同步覆盖本地状态，未读角标失真"
kind: "bug"
created_at: "2026-10-22T19:18:37+08:00"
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
note: "已在 t012 修复并验证（原 fix_ref: t0012）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t012；resolution=resolved；reason=已在 t012 修复并验证
- 迁移来源：原 p016

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：已在 t012 修复并验证（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p016` 已闭环（resolved）：已在 t012 修复并验证（原 fix_ref: t0012）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p016 迁移
