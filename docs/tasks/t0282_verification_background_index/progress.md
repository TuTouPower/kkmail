---
tid: "t0282"
slug: "verification_background_index"
title: "统一所有账号下的本地目录，后台整理验证码并突出显示与复制"
kind: "bug"
created_at: "2027-01-01T18:49:47+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0282_verification_background_index"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "8dddfcf819c9700e9b3307533d58aec16b935420"
spec_source_sha: "8dddfcf819c9700e9b3307533d58aec16b935420"
depends_on: ""
conflicts_with: ""
spec: "mail_account_navigation_and_read_state,inbox_ui_and_search,mail_sync_and_storage"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-01T19:04:17+08:00 | promoted: draft -> todo (review_level=full)
- 2027-01-01T19:27:00+08:00 | 后台核对：Worker 独立核对线程按批处理启用账号有效位置邮件，新增 `code_dirty` 优先级与迁移 `20270101_0008`；目录查询改为只读并报告待整理积压。侧栏把本地发件箱/验证码迁入所有账号区，统一几何、独立图标与独占选中；目录默认遮码并在揭示后首行展示大号等宽数字，缓存仅在当前登录会话保留，删除/停用/变更事件先取消在途查询再失效。
- 2027-01-01T19:39:00+08:00 | 首轮 review 修复：正文归档事件纳入验证码失效并过滤缓存旧记录；目录失效与账号删除事件补标记并驱动缓存清理；查询函数 abort 后拒绝回填；worker 索引异常增加指数退避与日志限频；补充摘要失效、后台线程续跑、日志无明文、对比度/深色/选中态与父级图标用例。
- 2027-01-01T19:55:00+08:00 | 首轮 review 收尾：归档进展仅在完成事件触发验证码失效；目录失效按多位置资格过滤缓存并更新仍保留位置；删除账号事件与前端断言补齐；不合格待检查邮件滞留部分索引的性能项转 t0288；e2e 对比度/深色/选中态与真实剪贴板断言纳入最新实测。
- 2027-01-01T20:24:00+08:00 | 第二轮 review 修复：收窄验证码缓存裁剪，仅按逐条归档完成、邮件删除、目录移除、账号停用/删除与逐消息位置清理，对账删除与归档批次汇总只触发失效重取；`account.updated` 载荷扩展 `account_id` 的既有断言同步并跑全量后端；日志无明文断言包住真实后台索引线程并查数据库实际列；前端验证码组件测试逐例清缓存；自动停用与重新启用凭据路径补发账号状态事件。
- 2027-01-01T20:37:00+08:00 | 第二轮修复复验：修改模块与关联后端回归 92 passed；前端全量 77 文件 773 passed、`tsc -b` 与 CSS/布局检查通过；stub 24 passed、全栈 17 passed。全量后端套件单次执行在基线无关 `test_application_exports`（`search.match_contexts` 未导出）失败并受单次时长上限中止，本 task 不改无关模块。
- 2027-01-01T20:42:00+08:00 | 第三轮 review PASS：代码轴零 finding，测试轴仅余 1 条 minor（自动停用账号事件 PostgreSQL 分支测试）转旁支草稿 t0289；全部 AC 复验有效，收尾交付。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-01T19:38:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0282_code_f0001|important|已修|归档完成事件纳入验证码失效与缓存过滤，目录保持打开时新识别码自动出现|src/frontend/src/hooks/useMailCoreRealtime.ts / src/frontend/src/components/code_folder.test.tsx|
|t0282_code_f0002|important|已修|远端目录失效与账号删除发布可识别事件，前端过滤失效缓存并取消在途查询|src/mail_core/sync/engine.py / src/mail_core/mail/application/accounts.py / src/frontend/src/hooks/useMailCoreRealtime.ts / src/frontend/src/components/SettingsModal.tsx|
|t0282_code_f0003|minor|已修|失效事件先按消息、账号或位置资格清理缓存页，再取消在途查询并失效|src/frontend/src/hooks/useMailCoreRealtime.ts / src/frontend/src/hooks/useMailCoreRealtime.test.ts|
|t0282_code_f0004|minor|遗留|不合格待检查行仍滞留部分索引，性能优化独立跟踪|t0288|
|t0282_code_f0005|minor|已修|后台索引异常采用封顶指数退避与日志限频|src/mail_core/worker/main.py|
|t0282_test_f0001|minor|已修|慢请求改为延迟成功响应，取消后不回填且列表保持最新结果|src/frontend/src/components/code_folder.test.tsx|
|t0282_test_f0002|minor|已修|补充仅摘要变化失效与独立 Worker 索引线程启停续跑断言|tests/mail_core/test_verification_codes.py|
|t0282_test_f0003|minor|已修|浏览器断言相对来源字号、WCAG 对比度与深色/选中态下数字完整可见|tests/e2e/sidebar_tree.spec.ts|
|t0282_test_f0004|minor|已修|捕获日志断言无明文验证码并检查消息表无明文列|tests/mail_core/test_verification_codes.py|
|t0282_test_f0005|minor|已修|父级图标加入互异断言并校验分组区无本地目录副本|src/frontend/src/components/Sidebar.test.tsx|

Round 1 verdict：FAIL（代码轴 t0282_code_f0001、t0282_code_f0002 important；测试轴 PASS）。全部 important 及 minor 已修，t0282_code_f0004 转 t0288，待 Round 2 复审。

### Round 2 (2027-01-01T20:19:24+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0282_code_f0006|minor|已修|对账删除仅触发验证码失效不按整目录裁剪，归档批次汇总仅失效不按整批裁剪；保留逐条完成、删除、目录移除与账号停用精确过滤|src/frontend/src/hooks/useMailCoreRealtime.ts / src/frontend/src/hooks/useMailCoreRealtime.test.ts|
|t0282_test_f0006|important|已修|`account.updated` 载荷扩展 `account_id` 属于停用/删除缓存过滤契约变更，同步两处旧断言并运行全量后端回归|tests/mail_core/test_account_update_lock_order.py / tests/mail_core/test_sidebar_group_scope.py|
|t0282_test_f0007|minor|已修|日志断言包住真实后台索引线程并查询数据库实际列确认无验证码明文列|tests/mail_core/test_verification_codes.py|
|t0282_test_f0008|minor|已修|验证码组件测试逐例清理共享 queryClient，避免跨用例缓存污染|src/frontend/src/components/code_folder.test.tsx|

Round 2 verdict：FAIL（测试轴 t0282_test_f0006 important；代码轴 PASS 仅 minor t0282_code_f0006）。全部 important 与 minor 已修，待 Round 3 复审。

### Round 3 (2027-01-01T20:41:00+08:00)

代码轴 Round 3 零 finding；测试轴 finding 处置：

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0282_test_f0009|minor|遗留|自动停用账号事件的 PostgreSQL 生产返回分支缺少直接断言，转旁支草稿补充真实会话测试|t0289|

Round 3 verdict：PASS（review_code.md 零 finding；review_test.md 仅 1 条 minor 遗留 -> t0289；AC 8/8 TICK-VALID）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：后端回归 `scripts/run-mail-core-tests.sh run -k "test_verification_codes or test_account_health_state_machine or test_account_update_lock_order or test_sidebar_group_scope or test_sync_delta or test_sync_engine_failure_unit or test_sync_retry_queue or test_t092_orthogonal_folder_lifecycle or test_sync_high_hardening or test_a320_folder_pause_revival"` 92 passed；前端 `vitest run` 77 文件 773 passed、`tsc -b`、CSS token 与布局契约检查通过；Playwright stub `sidebar_tree.spec.ts`、`message_navigation.spec.ts` 与 `outbox_pagination.spec.ts` 共 24 passed
- 黑盒：真实运行载体 FastAPI + Worker + PostgreSQL + SPA；`python3 scripts/run_full_stack_e2e.py` 17 passed，覆盖未打开目录前 Worker 后台整理完成、验证码目录遮码/揭示/复制与真实剪贴板、深浅色/选中态/相对字号/对比度、原信入口不改剪贴板及侧栏本地目录访问；证据目录 `.scratch/e2e_t0282/`（`full_stack.log`、`api_8cc01a36a44d.log`、`worker_8cc01a36a44d.log`、`stub_e2e.log`、`backend_tests_round3.log`、`frontend_tests.log`、`frontend_css_check.log`）
- review：Round 3 PASS（review_code.md 零 finding，review_test.md coverage 8/8 TICK-VALID；Round 1 的 2 important + 5 minor、Round 2 的 1 important + 2 minor 均已修闭环；Round 1 minor t0282_code_f0004 遗留 -> t0288，Round 3 minor t0282_test_f0009 遗留 -> t0289）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 后台独立分批核对并持久进度，新信与内容变更优先，目录查询只读；目录缓存跨目录切换复用并按会话与数据事件精确失效；侧栏本地目录与验证码展示符合全部 AC。遗留性能与测试覆盖两项由 t0288、t0289 跟踪。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
