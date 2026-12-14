---
tid: "t0209"
slug: "idle_watcher_catchup_backoff_semantics"
title: "t073 两条 idle watcher 用例失败：补偿失败退避与断开恢复"
kind: "bug"
created_at: "2026-11-23T22:14:11+08:00"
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
note: "\\_fingerprint 移除可变 updated_at，改用稳定凭据身份（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=\_fingerprint 移除可变 updated_at，改用稳定凭据身份；4 条 idle watcher 契约用例与完整 PG 套件 2243 passed 全绿
- 迁移来源：原 p091

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：\_fingerprint 移除可变 updated_at，改用稳定凭据身份（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p091` 已闭环（resolved）：\_fingerprint 移除可变 updated_at，改用稳定凭据身份（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p091 迁移
