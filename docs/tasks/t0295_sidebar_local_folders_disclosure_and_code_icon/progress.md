---
tid: "t0295"
slug: "sidebar_local_folders_disclosure_and_code_icon"
title: "本地发件箱与验证码支持侧栏折叠并更换验证码图标"
kind: "entry"
created_at: "2027-01-02T13:19:36+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0295_sidebar_local_folders_disclosure_and_code_icon"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "6bb3c5b70b101ccfadbafe19e7933a3c12a47848"
spec_source_sha: "cf278952f1f6ce460e2c7d5c763806f0dbb94cf9"
depends_on: "t0294"
conflicts_with: ""
spec: "inbox_ui_and_search"
note: "来源：用户反馈，侧栏本地条目缺少折叠按钮与验证码图标不合适"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-02T13:36:55+08:00 | promoted: draft -> todo (review_level=single)
- 2027-01-02T15:05:00+08:00 | 实现：本地发件箱与验证码入口加入分类一致的折叠按钮与按启用账号子项，展开键复用 `local:outbox` / `local:codes` 随偏好持久化；验证码图标改用 `ShieldCheck`；发件箱与验证码接口新增可选 `account_id` 在分页前过滤，前端导航记录账号筛选并在标题点击、导航重置、账号禁用/删除时清除，列表查询键与缓存更新按账号隔离。
- 2027-01-02T15:05:00+08:00 | 验证：`scripts/run-mail-core-tests.sh run -k "test_verification_code or test_outgoing or test_local_outbox"` 48 passed；`cd src/frontend && npm test`（vitest 全量 + openapi/css 检查）、`npx tsc -b`、`npm run lint`、`npm run build` 通过；stub 端到端全部 43 passed；全栈端到端 23 passed（证据 `.scratch/e2e_t0295/`）。
- 2027-01-02T15:20:00+08:00 | review 轮次 1 修复：账户失效校验提升到 App 层并监听账户查询缓存，折叠侧栏后停用/删除过滤账号也会清除本地目录筛选、账号分键缓存并回到全局收件箱；会话失效与登录成功统一重置本地目录筛选及发件箱/验证码缓存；设置页删除账号同步清除筛选；发件箱删除/撤销同时更新分账号与聚合缓存；补充折叠侧栏停用、账号删除、会话重置、过滤视图删除/撤销与轮询测试。全栈新增折叠侧栏停用过滤账号的真实浏览器断言。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-02T15:20:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0295_gen_f0001|important|已修|账户失效校验与会话重置清理提升到 App 层并同步设置页删除，折叠侧栏停用/删除账号会清除本地目录筛选与账号分键缓存；补齐折叠侧栏停用/删除与会话过期重登测试|src/frontend/src/App.tsx:1|
|t0295_gen_f0002|minor|已修|发件箱删除/撤销同时更新分账号与聚合缓存并按前缀失效，切回聚合视图不再短暂显示旧记录|src/frontend/src/components/local_outbox.tsx:203|
|t0295_gen_f0003|minor|已修|新增过滤视图删除、撤销与轮询续写带账号参数的直接测试|src/frontend/src/components/local_outbox.test.tsx:88|

### Round 2 (2027-01-02T15:22:00+08:00)

Round 2 零 finding（独立复审确认前轮 3 条 finding 已消除，6/6 AC `TICK-VALID`）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run-mail-core-tests.sh run -k "test_verification_code or test_outgoing or test_local_outbox"` 48 passed；`cd src/frontend && npm test`（79 files / 810 tests + openapi/css 检查）、`npx tsc -b`、`npm run lint`、`npm run build`、`.venv/bin/python scripts/export_openapi.py --check` 通过。
- 黑盒：真实 FastAPI + Worker + PostgreSQL + SPA 全栈端到端 23 passed，覆盖双账号折叠展开与启用账号子项、折叠集合跨刷新服务端保持、本地发件箱按账号过滤与标题恢复聚合、折叠侧栏停用过滤账号清空筛选、手机抽屉盾牌图标几何对齐；stubApi 浏览器端到端全部 43 passed，覆盖侧栏折叠/账号过滤、刷新保持、互斥选中与窄屏几何；证据 `.scratch/e2e_t0295/full_stack.log`、`.scratch/e2e_t0295/stub_e2e_all.log`、`.scratch/e2e_t0295/sidebar_tree.log`。
- review：独立单路评审 Round 1 判 FAIL（1 important、2 minor，AC-0005 `TICK-VOID`）；修复后 Round 2 PASS，前轮 3 条 finding 全部消除，本轮零 finding，6/6 AC `TICK-VALID`；见 `review_general.md`。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 本地发件箱与验证码入口支持与分类一致的折叠按钮与按启用账号子项，独立展开状态经服务端偏好跨刷新保持；点击标题进入聚合列表，点击账号子项进入服务端分页前过滤的单账号视图；账号禁用/删除/导航重置清除过滤；验证码入口更换为盾牌勾选图标并在桌面侧栏与手机抽屉保持一致。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
