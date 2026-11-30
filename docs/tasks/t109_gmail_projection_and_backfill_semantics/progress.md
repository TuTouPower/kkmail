---
tid: "t109"
slug: "gmail_projection_and_backfill_semantics"
title: "Gmail 派生投影成员生命周期与标签回填语义"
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
note: "来源：2026-11-30 十天累计改动审阅；Important 成员只增不减、host 配置漏判 Gmail、回填全失败仍写完成标记"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t109 依赖 t110 作为共享 full PG 基线。
- X02：采纳。t109 与 t108 登记冲突（迁移头与同步写路径）。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 109-01：采纳。补 Gmail delta 旧 UID 的 `X-GM-LABELS` 重读入口，parser/DTO 区分未提供/截断、明确空列表、包含标签三态，并验收统计与通知。
- 109-02：采纳。补“仍有另一物理位置必须保留”对照，并清理升级前已存在的 view-only 记录。
- 109-03：采纳。选择版本化完成状态：旧版本/历史错误完成记录视为未完成并参与默认重跑，不依赖破坏性清空；部分完成允许幂等重放，若跳过成功目录则持久化逐目录状态。
- 109-04：采纳。Gmail 判定改为邮箱域名或精确 host 白名单，禁止 `gmail` 子串；历史迁移冻结，新增迁移处理 host-only 存量目录及 checkpoint/队列/位置/统计。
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
