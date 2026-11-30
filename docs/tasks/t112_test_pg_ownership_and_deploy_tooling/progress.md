---
tid: "t112"
slug: "test_pg_ownership_and_deploy_tooling"
title: "测试 PG 会话所有权与部署引导可信性"
status: "backlog"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: "t110"
conflicts_with: ""
note: "来源：2026-11-30 十天累计改动审阅；共享测试 PG 被跨 worktree 关闭、超 2h 运行被回收、amd64 镜像引导 arch 错误、翻译测试未入门禁矩阵"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t112 依赖 t110；翻译用例门禁矩阵与本任务协同，t110 修复测试、t112 负责矩阵与 JUnit 取证。
- X02：采纳。t112 已登记依赖 t110，无需新增冲突。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 112-01：采纳。选择每 worktree 独立 compose project + 独立 PG/IMAP 容器 + OS 动态宿主端口；project 名由 canonical root 派生，端口从容器 inspect 读取并向测试/E2E 传播；保留真实双进程验收。
- 112-02：采纳。以真实 pytest 子进程身份 + heartbeat 判活，定义心跳周期、允许延迟、PID 复用、父退子存与核验失败的保留/回收规则；用假时钟与真实子进程验证。
- 112-03：采纳。覆盖分配、注册、显式 cleanup、stale、降级状态；A 分配时 B 关闭不得拆除 A；未知归属拒绝回收。
- 112-04：采纳。捕获真实 skopeo argv，覆盖 host/daemon 不同架构组合；用 JUnit 证明翻译用例实际运行并通过。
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
