---
tid: "t0269"
slug: "sender_oauth_complexity"
title: "拆分微软补授权与账号编辑中的权限校验分支"
kind: "entry"
created_at: "2026-12-30T11:32:21+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0269_sender_oauth_complexity"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "a392fc05b1e51f07900d43ef798aea52ed3a7557"
spec_source_sha: "a392fc05b1e51f07900d43ef798aea52ed3a7557"
depends_on: ""
conflicts_with: ""
spec: "account_connection"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-30T17:37:03+08:00 | promoted: draft -> todo (review_level=full)
- 行为保持型机械拆分：`stage_verified_response` 拆出作用域解析/缺失判定、Graph 身份核验、补授权身份核对、暂存凭据构建；`start_oauth_flow` 拆出请求校验、目标账户解析、客户端配置解析与授权 URL 构建；`update_account` 凭据变更块拆至 `_apply_account_credential_changes`，锁序与失败文案不变；前端账号表单拆出 `OauthCredentialFields` 与 `AccountAliasSection` 子组件。
- 基线先行：改动前 microsoft_oauth/provider_account/oauth_transport/account_credentials 83 passed、前端账号相关 51 passed；改动后同集复跑全绿，另加 accounts_api/test_t0250 19 passed、sender 6 passed。
- Review 后按 test_f0001 补跑 `provider_account_form.test.tsx` 与 `microsoft_account_form.test.tsx` 共 36 passed（未改冻结的测试行与交付文件）；基线失败按 f0002 立旁支 draft t0273。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-30T17:59:13+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0269_test_f0001|minor|已修|review 后补跑 provider_account_form 与 microsoft_account_form 两份测试 36 passed，补齐 AC-0004 前端证据；required 公式与基线逐字一致经 diff 核验|本 task 实施笔记补跑记录|
|t0269_test_f0002|minor|遗留|全栈证据真实但 OAuth 字段浏览器路径覆盖有限；provider_account_forms 基线失败非本 task 引入，另立旁支 draft 跟进|t0273|

Code 轴 Round 1 零 finding（verdict: PASS）。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run-mail-core-tests.sh run -k "microsoft_oauth or provider_account or oauth_transport or account_credentials"` 83 passed；`-k "accounts_api or test_t0250"` 19 passed；`-k sender` 6 passed；前端 `vitest run settings_account_form.countdown/settings_account_alias/settings_redesign/SettingsModal` 51 passed；`tsc -b` 与 `npm run lint` 通过
- 黑盒：真实 FastAPI + Worker + PostgreSQL + 生产 SPA 全栈 E2E 16 passed（证据 `.scratch/e2e_t0269/full_stack.log`）；快速 E2E `provider_account_forms.spec.ts` 1 passed、2 failed（Client ID 标签不可见），主仓基线同命令同签名失败，非本次引入
- review：full 双轴 Round 1 均 PASS（code 0 finding；test 2 条 minor：f0001 补跑两份账号表单测试 36 passed 留证，f0002 基线失败遗留 t0273）；`review-status` overall=PASS，next_action=finalize
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 后端三处多层校验分支按职责拆为具名辅助函数，授权用途、失败回退与行锁顺序不变。
- 前端账号表单拆出 OAuth 凭据字段与收件别名子组件，交互与校验不变。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
