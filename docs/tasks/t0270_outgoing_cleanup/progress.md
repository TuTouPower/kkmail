---
tid: "t0270"
slug: "outgoing_cleanup"
title: "发件箱摘要查询、返回类型与编辑器职责整理"
kind: "entry"
created_at: "2026-12-30T12:08:05+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0270_outgoing_cleanup"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a392fc05b1e51f07900d43ef798aea52ed3a7557"
spec_source_sha: "a392fc05b1e51f07900d43ef798aea52ed3a7557"
depends_on: ""
conflicts_with: ""
spec: "inbox_ui_and_search,mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-30T17:37:04+08:00 | promoted: draft -> todo (review_level=single)
- （首版分页约定已由 Round 1 返工取代，最终为下方 keyset 游标）发件箱 API：`GET /api/outgoing` 改 JSONB 摘要投影（不读正文/附件 data）+ `state`/`limit`/`offset` 分页，声明 `OutgoingSummary`/`OutgoingDetail` 响应模型并覆盖 PUT/send/undo；再生 `schemas/openapi.json` 与前端生成类型，前端 `Outgoing` 复用生成契约含 `due_at`。
- （首版合并方式已由 Round 1 返工取代）前端 `composer.tsx`：列表拆 `OutgoingRow`、附件区拆 `ComposerFiles`，轮询请求摘要页并支持「加载更早邮件」按需翻页，跨页去重合并（`mergeOutgoingPages`）。
- 后端 `mail/application/outgoing.py`：`store_files` 拆出 `_collect_uploads`/`_persist_uploads`，`prepare` 拆出 `_require_sender`/`_load_prepared_files`，配额与锁逻辑不变。
- 旧测试 wiring 随 URL 契约同步：`composer.test.tsx` 两处 stub 由 `endsWith('/api/outgoing')` 改为 `startsWith('/api/outgoing') && !includes('/api/senders')`，断言语义未改；新增前端分页合并测试与后端投影分页测试。
- Round 1 review 指出 4 条 important 后返工：分页改 keyset 游标（`before_updated_at` + `before_id`，子查询先取页再关联投影 JSONB），列表补 `exclude_draft` 且发件箱默认排除草稿；`DELETE` 声明 `bool` 响应模型并再生契约；前端改累积行状态（`mergeOutgoingRows` 按 id 合并刷新并保序），首屏刷新保留旧页行，删除/撤销/保存后即时更新状态并全局失效；补首屏插入不丢行与删除旧页草稿两回归测试。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T18:42:42+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0270_gen_f0001|important|已修|分页改 keyset 游标（updated_at,id），前端累积合并页面且首屏刷新保留旧页行，不再漏记录|composer.tsx, outgoing.py|
|t0270_gen_f0002|important|已修|已加载行纳入组件状态并按 id 合并刷新，删除/撤销/保存后即时更新并失效查询|composer.tsx|
|t0270_gen_f0003|important|已修|发件箱查询带 exclude_draft 排除草稿，草稿面板用 state=draft|outgoing.py, composer.tsx|
|t0270_gen_f0004|important|已修|DELETE 草稿声明 `bool` 响应模型并再生 OpenAPI 与前端类型|outgoing.py, schema.ts|
|t0270_gen_f0005|minor|遗留|查询参数 422 文案与 OpenAPI 结构不一致，属全局处理器范围|t0278|
|t0270_gen_f0006|minor|遗留|分页排序索引与 JSONB 投影下推验证需迁移与 EXPLAIN，非本 task 范围|t0277|

### Round 2 (2026-12-30T19:05:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0270_gen_f0007|minor|遗留|耗尽态在首屏刷新后重置属分页边界修整，PASS 后不改交付文件|t0279|
|t0270_gen_f0008|minor|遗留|合并保留离开筛选条件行属分页边界修整，PASS 后不改交付文件|t0279|
|t0270_gen_f0009|minor|遗留|前端字符串时间比较改数值比较，与边界修整合并跟进|t0279|
|t0270_gen_f0010|minor|遗留|历史回执行详情响应模型独立定义|t0280|
|t0270_gen_f0011|minor|遗留|后端分页回归补非草稿保留与同时间戳游标|t0279|
|t0270_gen_f0012|minor|已修|实施笔记首版分页参数与合并函数名已标注由 Round 1 返工取代|progress.md|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：返工后 `scripts/run-mail-core-tests.sh run -k "test_outgoing or test_outbox"` 18 passed；`-k test_outbox_list_is_projected_summary_with_pagination` 1 passed；前端 `vitest run composer.test.tsx composer.test.ts` 11 passed；`tsc -b`、`npm run lint`、`export_openapi.py --check` 与 `npm run openapi:check` 通过
- 黑盒：返工后真实 FastAPI + Worker + PostgreSQL + 生产 SPA 全栈 E2E 16 passed（含本地草稿最小化、刷新续写和手机全屏）；证据 `.scratch/e2e_t0270/full_stack.log`
- review：single 轴 Round 1 FAIL（4 important 已修、2 minor 遗留 t0277/t0278）；Round 2 PASS（6 minor：f0012 修笔记，其余遗留 t0279/t0280）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 发件箱列表以数据库摘要投影分页，轮询不再读取历史正文；草稿与发件箱响应声明模型并复用前端生成类型。
- 后端附件收集/落盘与发送预检拆出具名函数，前端列表与附件区拆出子组件并支持按需加载更早记录，发送与撤销行为不变。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
