---
tid: "t0291"
slug: "verification_ui_controls"
title: "整理验证码界面入口并移除正文上方重复验证码"
kind: "entry"
created_at: "2027-01-02T11:40:38+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0291_verification_ui_controls"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "fd7bc3c70b19c8413b806bd01b0276e10fb361a6"
spec_source_sha: "fd7bc3c70b19c8413b806bd01b0276e10fb361a6"
depends_on: ""
conflicts_with: "t0292"
spec: "inbox_ui_and_search"
note: "来源：用户反馈验证码界面隐藏按钮位置不合适，且验证码邮件正文上方重复展示数字"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-02 | implement: 验证码目录标题操作区新增「隐藏验证码」开关并置于写信按钮左侧，移除验证码详情正文上方重复的 CodeButtons；更新 inbox_ui_and_search spec 与组件/浏览器/全栈验证。
- 2027-01-02 | test: 原 full_stack.spec.ts 用例「本地验证码目录在桌面和手机打开原信，刷新恢复遮码」包含已取消的正文上方验证码条断言，整体替换为新用例「验证码目录入口与原信详情：隐藏开关在写信左侧，正文上方不重复验证码条」，保留目录遮码/复制覆盖并覆盖新行为。
- 2027-01-02 | baseline: 主仓与 worktree 的 `npm test` 均有既有失败 `src/design-system/usePopover.test.tsx > closes only the top-most layer on Escape and then the next one`；单独运行该文件通过。本 task 靶向测试、lint、类型检查、build、css:check、stub E2E 与全栈 E2E 均通过。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2027-01-02T12:10:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0291_gen_f0001|minor|遗留|本地发件箱无控件测试等待条件恒真，已转测试补强草稿|t0293|
|t0291_gen_f0002|minor|遗留|全栈刷新后遮码恢复断言较弱，已转测试补强草稿|t0293|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`cd src/frontend && npx vitest run src/components/code_folder.test.tsx src/components/MessageReader.test.tsx src/components/MessageList.test.tsx src/components/local_outbox.test.tsx src/components/verification_codes.test.tsx` 全部通过（151 项）；`npm run lint` 通过；`npx tsc -b` 通过；`npm run build` 通过；`npm run css:check` 通过；`npm run openapi:check` 通过；`BASE_URL=http://127.0.0.1:4173 node scripts/run_e2e.mjs sidebar_tree.spec.ts` 15 项通过（含新增 t0291 浏览器几何与详情断言）。完整 `npm test` 的既有 `usePopover` 顶部 Escape 用例在主仓与 worktree 同样失败，单独运行通过，非本 task 改动。
- 黑盒：运行 `python3 scripts/run_full_stack_e2e.py`（真实 FastAPI + Worker + PostgreSQL + SPA，隔离测试库），17 项全通过，含「验证码目录入口与原信详情：隐藏开关在写信左侧，正文上方不重复验证码条」；验证桌面/手机验证码目录开关顺序与无重叠、显隐/复制、原信正文展示且详情无重复验证码按钮。证据：`.scratch/e2e_t0291/full_stack.log`。
- review：PASS（`review_general.md`，Round 1：2 条非阻断 minor 均遗留至 t0293）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成验证码目录「隐藏验证码」控件移至写信按钮左侧并限定验证码界面显示，移除验证码邮件详情正文上方重复验证码条；列表快捷显示/复制保持。
- 独立 review PASS；2 条 minor 测试补强建议转 t0293，无遗留 critical/important。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
