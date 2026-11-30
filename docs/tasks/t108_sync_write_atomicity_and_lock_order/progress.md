---
tid: "t108"
slug: "sync_write_atomicity_and_lock_order"
title: "同步写路径原子性、锁序与 full-scan 状态机收口"
status: "backlog"
branch: ""
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: "t110"
conflicts_with: "t107,t109"
note: "来源：2026-11-30 十天累计改动审阅；分片异常覆盖前序成功、complete_job 锁序、无入口 full-scan 状态机与收尾租约泄漏"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。t108 依赖 t110 作为共享 full PG 基线。
- X02：采纳。t108 与 t109、t107 登记冲突；与 t107 的 front/background 合并语义按 t090 前台优先在 AC-005 验收。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径；旧测试处理遵循 AGENTS.md。
- 108-01：采纳。区分“有逐项结果/已发出但结果未知/明确未执行”，容量异常不得重排已完成分片，未知 move/trash 不盲目重放。
- 108-02：采纳。失锁后停止发送，未知操作保持 IN_PROGRESS 对账，未执行项安全转 PENDING，旧执行者不得回写或清除新 claim。
- 108-03：采纳。waiting-only target 也必须在首条 link UPDATE 前锁定，并补关闭 target 与完成 job 的双事务竞争。
- 108-04：采纳。只删除无 HTTP/应用入口的 full 请求与代际状态机；保留初次基线、游标失效重建、full_scan_complete 与 reconcile 门禁；迁移与 downgrade 提供历史数据处置。
- 108-05：采纳。覆盖四类入口、旧键在途 job、t090 前台优先；lease 在独立事务释放，cleanup 不覆盖原异常。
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
