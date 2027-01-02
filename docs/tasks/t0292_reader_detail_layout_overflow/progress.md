---
tid: "t0292"
slug: "reader_detail_layout_overflow"
title: "修复邮件详情地址行与工具栏溢出菜单交互"
kind: "bug"
created_at: "2027-01-02T11:40:39+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0292_reader_detail_layout_overflow"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "ea956524daaf4b1a24a17930fbddc187843fc57a"
spec_source_sha: "fd7bc3c70b19c8413b806bd01b0276e10fb361a6"
depends_on: ""
conflicts_with: "t0291"
spec: "inbox_ui_and_search,mail_account_navigation_and_read_state"
note: "来源：用户反馈发件人收件人强制分行、窄屏工具栏折叠不全、点击正文弹窗不消失"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-02 | implement: 移除 `.copy-address-text` 负 margin 修复末字符换行；发件人与收件人并入 `.reader-address-row` 可换行容器；窄屏折叠时通过 `MessageTools` 单一菜单收纳回复/回复全部/转发、会话切换、远程图片操作及全部原有动作并保留宽屏顺序；`useDismissLayer` 在窗口 blur 且 activeElement 为已连接 iframe 时收起弹层，覆盖正文 HTML iframe 点击。
- 2027-01-02 | test: `tests/e2e/reader_toolbar.spec.ts` 原 360px 断言要求回复与远程图片按钮常驻工具栏外侧，与新折叠契约冲突；已按新语义更新窄屏断言并保留 1440px 原几何/菜单覆盖，新增 t0292 地址行与紧凑菜单/iframe 收起用例；`full_stack.spec.ts` 新增真实运行态窄屏菜单收起用例。
- 2027-01-02 | baseline: 完整 `npm test` 仍存在主仓既有 `usePopover.test.tsx > closes only the top-most layer on Escape and then the next one` 偶发失败；本 task 靶向四文件 86 项、lint、tsc、build、openapi、css、stub E2E 42 项与全栈 E2E 18 项均通过。
- 2027-01-02 | review Round 1 修复：`Correspondence` 拆为常驻 `CorrespondenceProvider` 与可卸载 `CorrespondenceControls`，窄屏更多菜单关闭后会话历史与回复错误提示仍通过 portal 常驻；几何测试先等待 `MR07`/详情动作就绪再测量消除 1440px 竞态；360px 远程图片用例重命名并补键盘打开、Escape、焦点恢复断言；地址复制按钮负 margin 复位限定到 `.reader-address-line`，设置页等全局控件恢复原补偿。新增窄屏切换会话、回复失败提示与 iframe 点击断言后重跑通过。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-02T12:30:02+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0292_gen_f0001|critical|已修|Correspondence 拆为常驻 Provider 与可卸载 Controls，窄屏会话历史与错误提示保持挂载|src/frontend/src/components/correspondence.tsx|
|t0292_gen_f0002|important|已修|几何测试等待详情就绪后再断言，消除跨布局测量竞态|tests/e2e/reader_toolbar.spec.ts|
|t0292_gen_f0003|minor|已修|拆分 360px 紧凑用例标题并补键盘打开/Escape/焦点恢复断言|tests/e2e/reader_toolbar.spec.ts|
|t0292_gen_f0004|minor|已修|地址复制负 margin 复位仅限定在阅读器地址行，设置页保持原补偿|src/frontend/src/design-system/components.css|

### Round 2 (2027-01-02T12:43:00+08:00)

本轮零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`cd src/frontend && npx vitest run src/components/MessageReader.test.tsx src/components/correspondence.test.tsx src/components/reader_image_toolbar.test.tsx src/design-system/usePopover.test.tsx` 全部通过（86 项）；`npx tsc -b`、`npm run lint`、`npm run openapi:check`、`npm run css:check`、`npm run build` 通过；`BASE_URL=http://127.0.0.1:4174 node scripts/run_e2e.mjs` 42 项通过（含 reader_toolbar 8 项）；完整 `npm test` 的既有 `usePopover` 顶部 Escape 用例偶发失败与主仓基线一致。
- 黑盒：运行 `python3 scripts/run_full_stack_e2e.py`（真实 FastAPI + Worker + PostgreSQL + SPA，隔离测试库），18 项全通过，含「t0292: 窄屏全部阅读操作收入更多菜单，点击正文收起弹层」；验证 360px 工具栏仅保留更多按钮、菜单包含回复/回复全部/转发/会话切换/翻译/已读未读/删除/标星、切换会话即时影响历史显示、点击正文收起菜单。证据：`.scratch/e2e_t0292/full_stack.log`、`.scratch/e2e_t0292/stub_e2e_all.log`、`.scratch/e2e_t0292/reader_toolbar_stub.log`。
- review：PASS（`review_general.md`，Round 2：Round 1 的 1 critical + 1 important + 2 minor 全部已修复核，0 条新 finding）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 修复地址行布局与末字符换行：发件人与收件人同入可换行地址区域，地址复制按钮不再因负 margin 折断末字符，设置页全局样式保持原补偿。
- 修复窄屏工具栏折叠：折叠态仅保留「更多操作」按钮，回复/转发/会话切换/远程图片/翻译/已读未读/删除/标星等全部动作进入菜单；会话历史与错误提示常驻；点击正文 iframe 或纯文本自动收起弹层。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
