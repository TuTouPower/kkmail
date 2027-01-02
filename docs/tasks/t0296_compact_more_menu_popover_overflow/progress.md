---
tid: "t0296"
slug: "compact_more_menu_popover_overflow"
title: "修复窄屏更多操作弹层背景未覆盖全部菜单项"
kind: "bug"
created_at: "2027-01-02T13:19:37+08:00"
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
spec: "inbox_ui_and_search"
note: "来源：用户反馈，窄屏更多操作弹层部分按钮没有背景"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2027-01-02 | 最小复现：Playwright 390×844 打开更多操作菜单，弹层 `clientHeight=320`、`scrollHeight=328`，最后按钮底部超出背板 8px；`overflow-y: visible`。
- 2027-01-02 | 修复：菜单弹层纵向溢出改为自动滚动，`usePopover` 默认最大高度由 320 提升至 520（仍按可用视口夹取）；窄屏更多菜单与真实全栈窄屏用例补充菜单项包含于背板且无需滚动的几何断言。先红后绿：新增断言在修复前因最后一项超出背板失败。
- 2027-01-02T13:33:55+08:00 | finished: draft -> done (delivery_mode=direct; base=9a2c8cd9cdff)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npx vitest run src/design-system/usePopover.test.tsx src/design-system/motion.test.tsx` 12 项通过；`npx tsc -b`、`npm run lint`、`npm run css:check`、`npm run build` 通过；`git diff --check` 通过。
- 黑盒：真实 FastAPI + Worker + PostgreSQL + 生产 SPA 全栈 E2E（`scripts/run_full_stack_e2e.py`）18 项通过，其中窄屏更多菜单用例确认全部菜单项位于弹层背板内；stubApi 快速 E2E 42 项通过（含 360px 窄屏 13 项操作菜单几何断言）。证据：`.scratch/e2e_t0296/full_stack.log`、`.scratch/e2e_t0296/stub_e2e_all.log`、`.scratch/e2e_t0296/stub_reader_toolbar.log`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 菜单弹层表面增加纵向自动滚动，内容超出可用高度时不再溢出背景；弹出层默认最大高度提升至 520px 并按实际视口空间夹取。
- 新增窄屏更多菜单几何回归断言，保证所有菜单项包含在弹层背板内。

### 长期文档闭环

- `docs/specs/inbox_ui_and_search.md`：补充弹层内容超过可用视口高度时在背景内纵向滚动、不溢出背景的约定。
