---
tid: "t0271"
slug: "search_selection_cleanup"
title: "合并大批量缓存更新并整理搜索与选中操作分支"
kind: "entry"
created_at: "2026-12-30T13:04:36+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0271_search_selection_cleanup"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "61eeb812a049db704b7ec5cef22722e8c255e635"
spec_source_sha: "61eeb812a049db704b7ec5cef22722e8c255e635"
depends_on: ""
conflicts_with: ""
spec: "inbox_ui_and_search,mail_account_navigation_and_read_state"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-30T17:37:05+08:00 | promoted: draft -> todo (review_level=full)
- 大列表测量（200 封全选，真实 queries 缓存与 fetch stub）：复测读状态逐封 30.45ms vs 批量 7.81ms（3.9x），旗标逐封 99.31ms vs 批量 3.75ms（26.5x）；证据 `.scratch/e2e_t0271/bench_result.txt`，确认合并缓存更新与并发限制必要。
- 实现：新增 `lib/batch.ts` 共享并发限流器（上限 50）；`queries.ts` `setReadOptimistic` 支持失败收集模式（逐项回滚）、`postReadInOrder`/`flagOptimistic`/`flagOptimisticMany` 全部经共享限流，批量意图全部在点击时同步按原顺序登记后由限流器消费；`use_selection.ts` 读状态一次批量调用、旗标/删除按原顺序登记并经限流器并发，删除成功 ids 一次缓存移除，单封失败顺序保留与重试；`flagOptimisticMany` 用一次 `buildCachedMailIndex()` 取前态并去重，复测 200 项 99.31ms -> 3.75ms（26.5x）；抽出 `use_search_input.ts`、`use_mail_list_queries.ts`（MessageList 搜索/列表查询编排）、`use_reader_translation.ts`（MessageReader 翻译状态与处理），后端 `api_search` 拆出 `_search_account_ids`/`_search_filter_kwargs`/`_search_page_out`。Round 1 review 后修复：全部 intent 先登记后限流、flag 单次索引与复测、范围拆分落地、回滚共享了 `rollbackReadTargets` 并在失败收集模式同样触发列表失效、flag 去重与常量统一、新增全栈批量操作用例与顺序/删除/端点断言测试。Round 2 review 后修复：`_search_account_ids` 移回 try 块内恢复未知分组 404 并补单测；抽出 `scheduleFlagOperation` 共享单封/批量旗标入队、回滚、清理与单封末次完成后列表失效；删除未使用 `runInBatches` 与 MessageList 常量再导出；测量叙述同步最终基准；补读状态混合批量后单封顺序断言与删除并发上限断言。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T19:33:11+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0271_code_f0001|important|已修|所有批量意图点击时同步按序登记，共享限流器仅限制网络并发，后续单封操作排在批量之后|queries.ts/batch.ts|
|t0271_code_f0002|important|已修|flagOptimisticMany 用 buildCachedMailIndex 一次取前态；基准复测批量 3.75ms vs 逐封 99.31ms|queries.ts/bench_result.txt|
|t0271_code_f0003|important|已修|补齐拆分：MessageList 查询编排 hook、MessageReader 翻译 hook、列表搜索输入 hook、后端 api_search 辅助函数|use_mail_list_queries.ts/use_reader_translation.ts/mail.py|
|t0271_code_f0004|minor|已修|共享 rollbackReadTargets，失败收集模式与旧路径一致触发列表失效|queries.ts|
|t0271_code_f0005|minor|已修|flagOptimisticMany 按 mailKey 去重保留首次顺序|queries.ts|
|t0271_code_f0006|minor|已修|isCjkTrigger 不再导出，读批次统一复用 MUTATION_BATCH_SIZE|use_search_input.ts/queries.ts|
|t0271_test_f0001|important|已修|新增全栈真实批量用例覆盖设为已读/失败重试/标星/删除|full_stack.spec.ts|
|t0271_test_f0002|important|已修|批量读/旗标/删除测试按到达顺序断言完整 id 序列|queries.batch_selection.test.ts/use_selection.test.tsx|
|t0271_test_f0003|important|已修|新增批量删除路径测试：部分失败保留、成功移除缓存、重试递减|use_selection.test.tsx|
|t0271_test_f0004|minor|已修|测试 stub 校验端点/方法/载荷字段，flag 双批次失败且断言并发>1|queries.batch_selection.test.ts|

### Round 2 (2026-12-30T20:45:52+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0271_code_f0007|important|已修|`_search_account_ids`/`_search_filter_kwargs` 移回 try 块内，未知分组恢复 404；补单测|mail.py/test_api_search_validation.py|
|t0271_code_f0008|minor|已修|删除未使用 `runInBatches` 与 MessageList 常量再导出|batch.ts/MessageList.tsx|
|t0271_code_f0009|minor|已修|task/progress 测量数值同步最终 bench_result|task.md/progress.md|
|t0271_code_f0010|minor|已修|抽出 `scheduleFlagOperation` 共享单邮件旗标入队/回滚/清理与末次完成后列表失效，单封与批量共用|queries.ts|
|t0271_test_f0005|minor|已修|测量叙述同步最终证据数值|task.md/progress.md|
|t0271_test_f0006|minor|已修|补读状态混合批量后单封顺序断言与删除并发上限断言|queries.batch_selection.test.ts/use_selection.test.tsx|

### Round 3 (2026-12-30T20:57:16+08:00)

Round 3 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：Round 2 返工后前端 `vitest run queries.batch_selection/use_selection/queries.cache/MessageList/MessageReader/search_tools` 154 passed；`tsc -b`、`npm run lint`、`npm run build` 通过；后端 `scripts/run-mail-core-tests.sh run -k "search_messages or mail_search or test_api_search_validation or test_search_pagination"` 23 passed
- 黑盒：Round 2 返工后最终构建重跑真实 FastAPI + Worker + PostgreSQL + 生产 SPA 全栈 E2E 17 passed（含新增多选批量设为已读/单项失败重试/标星/删除真实用例）；测量证据 `.scratch/e2e_t0271/bench_result.txt`，全栈证据 `.scratch/e2e_t0271/full_stack.log`
- review：full 双轴 Round 3 PASS（code/test 均 0 finding，reviewed_scope `3e6468a5b4e2d973`）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 200 项全选测量复测确认开销：读状态逐封 30.45ms vs 批量 7.81ms（3.9x），旗标逐封 99.31ms vs 批量 3.75ms（26.5x）；批量读状态/旗标单次缓存遍历、共享并发上限 50，单封失败逐项保留与回滚，提交顺序不变；搜索输入防抖、列表查询编排与阅读器翻译抽出独立 hook。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
