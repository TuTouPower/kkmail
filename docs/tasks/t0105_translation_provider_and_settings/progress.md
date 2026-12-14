---
tid: "t0105"
slug: "translation_provider_and_settings"
title: "翻译能力架构重构与设置入口"
kind: "entry"
created_at: "2026-11-30T04:31:10+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0105_translation_provider_and_settings"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "50ece14af584ef42d6e361d80149cdb223d8545b"
spec_source_sha: "730382c9a3c9d8e27b59c546aee727697e84a307"
depends_on: ""
conflicts_with: "t0104"
spec: "inbox_ui_and_search"
note: "来源 p114、p115；修 availability 死锁、移除测试假绿、设置入口、按钮迁移工具栏、统一动作原语"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- **根因修复**：`browserTranslation.ts` 的 `availability()` 守门从「仅 available 才 create」改为 `downloadable`/`downloading` 也调用 `create()`（带 `downloadprogress` 回调 + user activation），新增 `TranslationProgress` 与独立下载超时（300s）；`unavailable` 才回退。
- **统一抽象**：新增 `translationProvider.ts`（`translateSegments` + `TranslationNotConfiguredError`），端侧/服务端选择与 503 分类集中到 provider，MessageReader 不再硬编码双路径；错误文案改为可操作指引。
- **设置入口**：后端 `settings_store.py` 把 7 个非 secret 翻译键加入白名单并校验，`translation_config_from_settings` 把 DB 覆盖层叠到 env 配置，`api_translate_message` 每次调用读取 DB 覆盖；`translation_credential_ref` 为指针名（不触发 secret 过滤），密钥本体仍由部署提供。
- **UI 迁移**：翻译按钮从正文发件人行移到右上角工具栏 MR11 之前，复用 `reader-action` 36×36 图标按钮（`Languages`），loading/下载进度/error 通过 `title`/`disabled` 表达；MR15 语言标签与错误行保留。新增设置页 ST17「翻译服务」表单（用 `Select` 原语，非原生 select）。
- **测试**：移除 `availability()` 假 stubs 成 `'available'` 的假绿；`browserTranslation.test.ts` 改为验证 `downloadable`/`downloading` 触发 `create()` + 进度上报；新增 `translationProvider.test.ts`（3 用例）；`MessageReader.test.tsx` 选择器改 `[data-ui=MR14]` 并断言 title/aria-label；SettingsModal 增翻译表单 PUT 断言；后端增 settings 校验与 config 覆盖单测。
- 环境：worktree 手工软链 `node_modules` 与共享 `info/exclude` 锚定规则，未作为交付物暂存。
- AC-009 `[deploy]`：真实桌面浏览器语言包下载与在线服务可用性为 operator-owned；自动证据（组件/E2E 分流 + 后端配置覆盖单测）已覆盖实现层，可测试性声明按 t103 先例 trust_prior 打勾；未产出真实浏览器冒烟脱敏文件。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-30T05:26:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0105_test_f0001|important|已修|AC-003 断言补上可操作指引文本「设置 → 通用 → 翻译服务」与「支持端侧翻译的浏览器」，不再是只断言新文案前缀；缺陷代码若删指引该用例会失败|`src/frontend/src/components/MessageReader.test.tsx`|
|t0105_code_f0001|minor|已修|从 ST17 移除半接线且超出非范围的「目标语言」字段（后端固定简体中文），避免改值后 MR15 与译文不一致|`src/frontend/src/components/SettingsModal.tsx`|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足（AC-009 为 `[deploy]`、operator-owned，按 t103 先例 trust_prior 打勾）
- 测试：`npm test`（vitest，含 browserTranslation/translationProvider/MessageReader/SettingsModal 97 项）全绿；`npx tsc -b`、`npm run build`、`npm run lint`（--deny-warnings）通过；模板 contract 389 passed/1 skipped；desktop `npm test` 通过；敏感文档扫描 0 违规；后端 `tests/mail_core` unit 模式 1583 passed / 630 skipped。
- 黑盒：`npm run test:e2e` 29 passed，含翻译回退路径 E2E（`[data-ui=MR14]` 工具栏按钮）与 360px 几何门禁。
- review：Round 1 FAIL（test f001 AC-003 可操作指引缺断言、code f001 目标语言半接线），两条已修；Round 2 双轴 PASS，0 新 finding，reviewed_scope=9302283195b68be6，AC 全 TICK-VALID（AC-009 trust_prior）。
- AC 判定：见 `task.md` 行内打勾（AC-001 ~ AC-009 全勾，AC-009 `[deploy]`）

### 结果摘要

- 从根因修复端侧翻译死锁（downloadable/downloading 触发 create），统一 TranslationProvider，补应用内翻译设置入口与凭据安全，迁移按钮至工具栏并统一图标样式，移除测试假绿。

### 长期文档闭环

- specs_index: docs/specs/inbox_ui_and_search.md 的 tasks 清单已登记 t105。
- blueprint: `docs/blueprint/conventions.md` 第十六节第 1 条更新为统一 TranslationProvider、下载流程与设置入口契约；`config/.env.example` 补充运行时设置说明。
