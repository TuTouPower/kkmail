---
tid: "t0273"
slug: "provider_account_forms_baseline_failure"
title: "修正 Microsoft 新建账户与重新授权浏览器测试"
kind: "bug"
created_at: "2026-12-30T18:00:24+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0273_provider_account_forms_baseline_failure"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "563c314a9cbed28a05e98d8e8d51fc815d7f3e5d"
spec_source_sha: "563c314a9cbed28a05e98d8e8d51fc815d7f3e5d"
depends_on: ""
conflicts_with: ""
spec: "account_connection,testing_quality"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-31T09:26:17+08:00 | promoted: draft -> todo (review_level=single)

- 原两例依赖已移除的新增凭据输入和旧版 Azure 帮助步骤，基线 2 失败 1 通过。替换为分离的新增和编辑场景，检查当前帮助流程及官方链接。仅修改浏览器测试和模拟接口，长期规格不变。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：Chromium provider_account_forms.spec.ts 6/6，默认快速 E2E 33/33，oxlint --deny-warnings 检查两个变更文件通过。
- 黑盒：Vite preview + Chromium，模拟 Web API，切换 Google IMAP 与 Microsoft、展开高级选项、默认及自定义应用交换、取消、设备码重新授权与剪贴板成败，320px 下无横向溢出，创建和更新请求各一次。证据 .scratch/e2e_t0273/forms.log 和 .scratch/e2e_t0273/quick.log。
- review：PASS，Round 1 零 finding
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 新增与编辑流程独立覆盖，保留跨供应商切换、弹窗焦点、授权请求及窄屏交互检查。

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
