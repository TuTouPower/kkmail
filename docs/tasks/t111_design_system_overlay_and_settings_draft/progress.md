---
tid: "t111"
slug: "design_system_overlay_and_settings_draft"
title: "前端设计系统弹层原语与设置草稿收口"
status: "backlog"
branch: ""
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: "t110"
conflicts_with: "t110"
note: "来源：2026-11-30 十天累计改动审阅；原生 select 遗留选择器、弹层裁剪、菜单双状态机、设置共享草稿与进度丢失"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。本 task 无后端 PG 变更，但全仓门禁需 t110 修复翻译 API 红项；t111 依赖 t110 作为共享门禁基线，t110 合入后再执行。
- X02：采纳。t111 与 t110 登记冲突。
- X03：采纳。测试策略写明 test_cmd 与 blackbox_verify 的命令与取证口径。
- 111-01：采纳。补宽屏滚动容器与 360px 的底行弹层 E2E，覆盖翻转、命中、滚动跟随、选项点击、外部点击与关闭；复用改为结构约束，行为 AC 分别验证各调用方与嵌套 Escape。
- 111-02：采纳。草稿验收断言 PUT 字段集合、服务端未提前持久化、刷新后继续保存、失败保留；迟到 progress 不覆盖终态。
- 111-03：采纳。门禁扫描全部 design-system CSS，覆盖 @media/@container min/max/range；CSS 原生选择器与 TSX 原生控件分开验证。
- 未采纳项：无。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t000_code_f001|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / pNNN / tid|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：待执行时填写
- 黑盒：待执行时填写
- review：待执行时填写
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 待执行时填写；遗留只写引用，不复制正文

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
