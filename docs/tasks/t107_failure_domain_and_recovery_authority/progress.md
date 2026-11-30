---
tid: "t107"
slug: "failure_domain_and_recovery_authority"
title: "失败域与后台恢复生命周期权威收口"
status: "backlog"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: "t110"
conflicts_with: "t108"
note: "来源：2026-11-30 十天累计改动审阅；OAuth 永久认证失败未入 AUTH、半开恢复破坏后台隔离、暂停账号与 IDLE 关停残留"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t107 依赖 t110 作为共享 full PG 基线。
- X02：采纳。t107 与 t108 登记冲突（worker/main 恢复发现入队同一处）。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 107-01：采纳。增加 AUTH 后停止 token 请求与同步重试、API/UI 重新授权状态、非永久错误对照。
- 107-02：采纳。补 AUTH/TRANSPORT/UNKNOWN/CONTROL 结算矩阵、双 Worker claim 过期、旧执行者不回写与重试终止条件。
- 107-03：采纳。选择保留 UNREACHABLE 语义但有界只读复探：成功转 connected，持续失败保持 unreachable 并更新探测时间；候选/claim/结算均覆盖暂停账号，并与凭据失效区分；同步修订 t087 口径。
- 107-04：采纳。活跃会话与既有 closing 资源统一 abort，共享 deadline 显式，不可退出 reader 记录可观测处置；后台永久 AUTH 仍按账号级结算。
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
