---
tid: "t106"
slug: "unified_egress_security_boundary"
title: "统一出站网络强制安全边界与端点校验"
status: "backlog"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: "t110"
conflicts_with: "t110"
note: "来源：2026-11-30 十天累计改动审阅；出站策略可选、直连回退、代理目标规范化与端点配置校验缺口"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t106 依赖 t110 作为共享 full PG 基线，t110 未合入前不宣称 full PG 全绿。
- X02：采纳。t106 与 t110 登记冲突（settings_store/translation service 相邻）。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 106-01：采纳。选择把所有 HTTP(S) 调用点（含远程图片代理）纳入统一网关；图片使用 direct-only 策略配置，不再保留第三套出站实现。
- 106-02：采纳。明确直连/SOCKS5 本地解析、CONNECT/SOCKS5h 代理解析信任边界、策略不满足时 fail-closed，以及代理优先级与 allow CIDRs。
- 106-03：采纳。增加每跳重定向校验、跨源 Authorization 剥离、非法端口、存量 DB/环境端点与静态/建连双层校验。
- 106-04：采纳。选择拒绝全部 SVG（415），不实现允许子集，不保留静态扫描放行路径；同步修订 active spec。
- 106-05：采纳。补 TLS 成功/名称不符/自签失败三对照；隧道使用可判定时限并覆盖内侧 EOF、外侧 EOF、重复关闭资源计数。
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
