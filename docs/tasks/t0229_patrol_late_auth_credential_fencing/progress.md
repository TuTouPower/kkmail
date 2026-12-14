---
tid: "t0229"
slug: "patrol_late_auth_credential_fencing"
title: "裁决巡检晚到 AUTH 结算的凭据失效副作用是否按租约世代 fencing"
kind: "entry"
created_at: "2026-11-29T01:00:17+08:00"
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
note: "裁决选 (b)。仅当租约世代接受冷却结算时，才在同一事务执行 mark_credential_invalid 并停用同步。半开租约保留到该账号本轮最后一个所选目录，迟到旧世代 AUTH 只记对应目录失败。三条 AUTH 交错先红后绿，含首探测成功后三世代交错。定向 51 项与官方全量均通过。（原 fix_ref: t0102）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：t102；resolution=resolved；reason=裁决选 (b)。仅当租约世代接受冷却结算时，才在同一事务执行 mark_credential_invalid 并停用同步。半开租约保留到该账号本轮最后一个所选目录，迟到旧世代 AUTH 只记对应目录失败。三条 AUTH 交错先红后绿，含首探测成功后三世代交错。定向 51 项与官方全量均通过。
- 迁移来源：原 p111

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：裁决选 (b)。仅当租约世代接受冷却结算时，才在同一事务执行 mark_credential_invalid 并停用同步。半开租约保留到该账号本轮最后一个所选目录，迟到旧世代 AUTH 只记对应目录失败。三条 AUTH 交错先红后绿，含首探测成功后三世代交错。定向 51 项与官方全量均通过。（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p111` 已闭环（resolved）：裁决选 (b)。仅当租约世代接受冷却结算时，才在同一事务执行 mark_credential_invalid 并停用同步。半开租约保留到该账号本轮最后一个所选目录，迟到旧世代 AUTH 只记对应目录失败。三条 AUTH 交错先红后绿，含首探测成功后三世代交错。定向 51 项与官方全量均通过。（原 fix_ref: t0102）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p111 迁移
