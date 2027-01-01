---
tid: "t0279"
slug: "outbox_paging_edge_cases"
title: "修复本地发件箱翻页、排序与投递状态刷新边界"
kind: "bug"
created_at: "2026-12-30T19:09:21+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0279_outbox_paging_edge_cases"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "b98c4b04c378ba2eab63cf8a77709f3fe93c08dc"
spec_source_sha: "541c0e3f09a275c0f1f4c02744810c0a89b6cccf"
depends_on: "t0275"
conflicts_with: "t0276,t0277,t0280"
spec: "inbox_ui_and_search"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-31T09:26:18+08:00 | promoted: draft -> todo (review_level=full)

- 50、51、100 条尾页测试均先失败。改为多取一条判尾并重读已加载边界。删除旧的字符串排序工具；旧删除测试固定返回 50 条并假定仍有下一页，替换为真实前探与迟到刷新交错场景，保留过期撤销断言。服务端沿用 t0277 过滤与索引。

- 首轮发现两处竞态均先补失败测试。重新加载分页时若前探记录在相邻请求间变化则丢弃该批并重读。删除成功后立即退出匹配详情。

- 第二轮补 52 项场景，非页首选中项移动后独立核对详情，只有已受理或不存在才允许移除。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-01T16:26:18+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0279_code_f0001|important|已修|跨页交接检查预读项与修订号，失配时重读|src/frontend/src/components/local_outbox.tsx:57|
|t0279_code_f0002|important|已修|删除成功立即退出对应详情|src/frontend/src/components/local_outbox.tsx:163|

### Round 2 (2027-01-01T16:28:38+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0279_code_f0001|important|已修|非页首选中项缺席时独立核验状态，仍可见则重新加载|src/frontend/src/components/local_outbox.tsx:40|

Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：隔离 PG 分页及计划 3 通过，Vitest local_outbox 11 通过，oxlint、tsc、Vite 构建、diff 检查通过。
- 黑盒：真实 Chromium + Uvicorn + PG，400 受理项隐藏，101 项按 50、50、1 拼接匹配完整排序，游标保留微秒。Chromium 受控刷新、失效、迟到、撤销及删除 4 通过。证据 .scratch/e2e_t0279/real3.log，.scratch/e2e_t0279/preview.log，.scratch/e2e_t0279/pg.log。
- review：PASS，Round 3 代码与测试均通过，首轮两项问题已消除。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 前探一项判断尾页，保留微秒精度。跨页刷新核对目标，撤销后可重读详情，删除成功即离开对应详情。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
