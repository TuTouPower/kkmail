---
tid: "t0118"
slug: "google_translate_provider"
title: "新增 Google 翻译服务提供方"
kind: "entry"
created_at: "2026-12-06T01:42:13+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0118_google_translate_provider"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "7f7c79be5e82f46cdf0501bac916224ce3589c58"
spec_source_sha: "7f7c79be5e82f46cdf0501bac916224ce3589c58"
depends_on: ""
conflicts_with: ""
spec: "inbox_ui_and_search"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 后端：新增公开设置 `translation_provider`（`openai`/`google`，缺省 `openai`），配置与启动校验支持 `MAIL_CORE_TRANSLATION_PROVIDER`；Google 模式不再要求端点/模型/密钥。
- Google 路径：按 100 段 / 4500 字符分块，POST `translate_a/t` 多 `q`，顺序解析 `[译文, 检测语言]`，空白片段本地恒等，占位符与 URL 原样恢复；错误沿用既有超时/不可达/无效响应映射。
- 限制接口按 provider 返回 100 段 / 4500 字符 / 20 秒；设置页新增「翻译服务」选择，Google 模式下隐藏 OpenAI 端点/模型/私网/密钥/字符/超时字段并显示无需配置提示。
- 真实网络直连 Google：`Hello world` / `Good morning` / 空片段 / 含 URL 与验证码片段返回 `你好世界` / `早上好` / 空 / `访问 https://example.com 并输入代码 123456`，顺序与占位符保持。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-06T02:00:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0118_gen_f0001|important|已修|恢复 AC-006 的 `[deploy]` 原文并完成真实部署验证：从本 worktree 构建 `kkmail-app:t118`，以独立容器连生产 DB、独立端口启动，Playwright 登录后切 Google 提供方点击翻译，2.3 秒显示「译文 · 简体中文」；验证后移除临时容器与镜像。|`docs/tasks/t0118_google_translate_provider/task.md`|
|t0118_gen_f0002|minor|已修|补充配置层测试：默认 openai、google 无需端点/模型、非法 provider 拒绝、openai 仍要求端点。|`tests/mail_core/test_config.py`|
|t0118_gen_f0003|minor|已修|补充 Google 字符预算分块测试。|`tests/mail_core/test_translation_service.py`|

### Round 2 (2026-12-06T02:15:00+08:00)

Round 2 零 finding。首轮 3 条 finding 全部复核为已消除，AC-001 ~ AC-006 全部 `TICK-VALID`，verdict PASS。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：后端 `scripts/run-mail-core-tests.sh unit` 1943 passed / 657 skipped；DB 用例 `translation_provider` 与 `google_provider_limits` passed；前端 `npm test` 60 files / 686 passed，`npm run lint` 0 warnings，`npx tsc -b` 通过，`npm run build` 通过；模板契约 400 passed / 1 skipped；敏感扫描 0 违规。
- 黑盒：`npm --prefix src/frontend run test:e2e` 32 passed；真实网络 Google 直连验证通过；真实部署验证：本 worktree 构建 `kkmail-app:t118` 临时容器连生产 DB 启动，Playwright 登录后切 Google 提供方点击翻译，2.3 秒显示「译文 · 简体中文」（AC-006），验证后清理临时容器与镜像。
- review：Round 1 FAIL（1 important / 2 minor）全部已修；Round 2 PASS，0 新 finding，AC 6/6 TICK-VALID
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 新增 Google 翻译提供方与设置页选择；OpenAI 兼容路径与既有引擎分流不变。无遗留 finding。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
