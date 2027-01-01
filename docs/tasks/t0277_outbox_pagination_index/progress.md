---
tid: "t0277"
slug: "outbox_pagination_index"
title: "验证并优化本地发件箱可见记录分页与摘要查询"
kind: "entry"
created_at: "2026-12-30T18:58:25+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0277_outbox_pagination_index"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "541c0e3f09a275c0f1f4c02744810c0a89b6cccf"
spec_source_sha: "541c0e3f09a275c0f1f4c02744810c0a89b6cccf"
depends_on: "t0275"
conflicts_with: "t0276,t0279,t0280"
spec: "mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-31T09:26:18+08:00 | promoted: draft -> todo (review_level=full)

- 基线测试首屏排序输入 600 行，红灯。固定可见 600 条，已受理由 1000 扩大至 20000，深页从第 501 条起。大样本无索引首屏和深页各扫描 20600 行，排序输入 600 和 100 行。普通组合索引首屏仍过滤 20000 条。可见部分索引配合先取页再投影，最终两页各扫描 50 行且无排序。小样本深页优化器选位图，排序输入 100 行。仅扩大页外正文和附件时 TOAST 块访问为零，扩大页内正对照 2800 次。只新增可逆索引，产品规格无变化。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：隔离 PG 定向分页、可见性和结构漂移 4 项通过，分页与大字段成本文件 2 项通过（含重复的分页用例）。OpenAPI 校验与 git diff --check 通过。
- 黑盒：独立 Uvicorn + PostgreSQL，HTTP 登录并取 12 页共 600 项与全排序一致，第 13 页为空。隔离库 pg_dump 后跨库恢复，升级、回退、再升级后 7 种状态、修订号、附件和 Blob 引用逐字段一致，未启动投递。证据 .scratch/e2e_t0277/http.log，.scratch/e2e_t0277/restore.log，.scratch/e2e_t0277/compare.log，.scratch/e2e_t0277/toast.log，.scratch/e2e_t0277/cost.log，.scratch/e2e_t0277/pg.log。
- review：PASS，Round 1 零 finding
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 本地发件箱按可见项索引分页，只提取命中页摘要。保留已受理回执及原有投递状态。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
