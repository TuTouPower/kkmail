---
tid: "t113"
slug: "sync_scope_and_deferred_settlement"
title: "重构同步控制面：统一意图/计划/目标与数据驱动结算"
status: "backlog"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: "t107,t108"
note: "来源 p116、p117；按开发铁律将症状级修复重写为同步控制面重构：统一视图/API SyncIntent、SyncPlan/SyncTarget 调度与数据驱动完成判定，删除父子后台请求与 needs_successor 结算权威。"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格重写（2026-12-01）

- 按开发铁律将 task 从 p116/p117 的症状级修复重写为同步控制面重构：统一 `SyncIntent` / `SyncPlan` / `SyncTarget` / `SyncExecution`，删除父子后台请求、`needs_successor` 与 job-link 结算权威；p116/p117 保留为证据与 fix_ref 来源。
- 补齐视图作用域矩阵：视图同步只同步当前视图显示范围（已发送分类只同步已发送，已发送文件夹只同步该文件夹；所有未读按收件箱处理；过滤/搜索不改变目标）；A21 账号级维护只保留给设置页与初始化；新增 AC-010 覆盖派生只读视图、不可选/已消失文件夹、停用账号、同角色多别名。
- 与 t107、t108 冲突登记，串行执行。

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
