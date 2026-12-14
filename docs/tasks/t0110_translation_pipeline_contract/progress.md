---
tid: "t0110"
slug: "translation_pipeline_contract"
title: "翻译管道单一输入契约与配置真相"
kind: "entry"
created_at: "2026-11-30T16:57:20+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0110_translation_pipeline_contract"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "ae32fae082a3912ae1a34d32e22e6c57feee1dcd"
spec_source_sha: "ae32fae082a3912ae1a34d32e22e6c57feee1dcd"
depends_on: ""
conflicts_with: "t0106,t0111"
spec: "inbox_ui_and_search"
note: "来源：2026-11-30 十天累计改动审阅；前后端片段契约分叉、目标语言配置不生效、拉丁语误判、超时未透传、t103 API 测试失效"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

### 规格审阅处置（2026-11-30，基线 f6010a33）

- X01：采纳。基线 `test_translation_api.py` 因零参替身与 `config=` 调用不匹配为 2 failed；t110 是共享 full PG 基线，先修复该签名，其他 task 依赖本任务。
- X02：采纳。t110 与 t111、t106 登记冲突（前端翻译/设置与后端端点相邻）。
- X03：采纳。测试策略写明 full PG、test_cmd、blackbox_verify 的命令与取证口径。
- 110-01：采纳。定义有效限额来源、Python/JS 码点统一计量、单段切分与回填、非 BMP、边界、失败/切取取消。
- 110-02：采纳。明确纯文本/空白/控制字符语义，隐私验收落在阅读器提取与实际外发内容，保留 textContent 写回安全测试。
- 110-03：采纳。浏览器内部语言标记 `zh` 与 API `zh-CN` 分开；LanguageDetector 可用才用且不触发下载，保留已知语言对下载契约；自测与正文路径分开反馈。
- 110-04：采纳。环境/DB 共用校验，区分服务端整批时限、客户端等待余量与分批总时限。
- 110-05：采纳。删除边界限定运行时字段、公开设置、部署示例与 active spec；保留 API `target_lang`，历史文档不扫描，存量 DB 键清理并拒绝再次写入。
- 未采纳项：无。

### 实施记录（2026-11-30）

- 后端新增 `mail_core/translation_contract.py` 作为限额与目标语言单一真相：段数 500、码点字符 1–2000000、超时 1–600 秒；env 与 DB 设置共用校验。
- `TranslationService` 允许 `<`/`>` 与引用前缀；空白片段按索引恒等回填且不外发；仅拒绝除 `\t`/`\n`/`\r` 外的 C0/C1 控制字符；目标语言固定 `zh-CN`。
- 新增 `GET /api/mail/translation/limits` 暴露生效段数/字符/超时；迁移 `20261130_0010` 清理存量 `translation_target_lang`，设置写入继续拒绝该键。
- 前端 `splitLongSegment` 按句子/空白切分并以 gap 索引原位回填；`TranslationProvider` 按服务端限额分块、跳过空白、客户端等待服务端超时 + 5 秒、每批前检查取消信号。
- `LanguageDetector` 仅在 `availability() === 'available'` 时创建；拉丁脚本在 detector 不可用时不再猜 `en`，直接回退服务端；设置自测只覆盖 en→zh 并明确阅读页独立反馈。
- 同步 `docs/specs/inbox_ui_and_search.md`、`docs/blueprint/conventions.md`、`config/.env.example`、`src/mail_core/README.md` 与 OpenAPI/前端生成契约。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-30T19:00:33+08:00)

独立 code review 结论 FAIL（2 important + 1 minor），test review 结论 PASS（2 minor）。

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0110_code_f0001|important|已修|新增整次翻译总预算（10 分钟，单批上限取较大者）与 200 批上限；预算耗尽取消剩余批次并返回 timeout，同步契约与测试|src/frontend/src/lib/translationProvider.ts:46,192；docs/blueprint/conventions.md:284|
|t0110_code_f0002|important|已修|服务端路径在切分前统一保护 URL/验证码，splitLongSegment 将 `{{KKn}}` token 视为原子不可切|src/frontend/src/lib/translationProvider.ts:184；src/frontend/src/lib/mailTranslation.ts:84|
|t0110_code_f0003|minor|已修|修正 conventions 中被真实控制字符破坏的 `\t`/`\n`/`\r` 文本并补 CR|docs/blueprint/conventions.md:284|
|t0110_test_f0001|minor|已修|新增客户端超时接线用例：31 秒不中止、35 秒后归类 timeout|src/frontend/src/lib/translationProvider.test.ts:206|
|t0110_test_f0002|minor|已修|新增第 2 批 502 时整体 reject、不返回已完成后批次的用例|src/frontend/src/lib/translationProvider.test.ts:228|

### Round 2 (2026-11-30T20:28:14+08:00)

Round 2 code review FAIL（1 important + 2 minor），test review FAIL（1 important）。

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0110_code_f0004|important|已修|token 扫描仅匹配真实 `{{KKn}}`，未闭合花括号改为单指针线性扫描；普通花括号正常切分，并补普通/20 万未闭合花括号测试|src/frontend/src/lib/mailTranslation.ts:78；src/frontend/src/lib/mailTranslation.test.ts:103|
|t0110_code_f0005|minor|已修|拆出 `collectTokenSpans` / `chooseCut` / `avoidTokenSplit`，主循环只负责 gap 回填|src/frontend/src/lib/mailTranslation.ts:78,110,125|
|t0110_code_f0006|minor|已修|翻译端点 docstring 改为固定 Simplified Chinese (zh-CN)，并重生成 OpenAPI|src/mail_core/api/mail.py:660|
|t0110_test_f0003|important|已修|31 秒断言 promise 尚未 settle，新增 31 秒慢响应成功用例；30 秒默认超时会直接失败|src/frontend/src/lib/translationProvider.test.ts:221,230|

### Round 3 (2026-11-30T20:38:00+08:00)

Round 3 code review PASS（1 minor），test review PASS（0 finding）。

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0110_code_f0007|minor|已修|`splitLongSegment` docstring 改为“边界空白进 gap、内部空白随 core”，与实现一致|src/frontend/src/lib/mailTranslation.ts:142|

### Round 4 (2026-11-30T20:45:00+08:00)

Round 4 最终复审：code review PASS（0 finding），test review PASS（0 finding），`review-status` overall=PASS、review_scope=ok、ac_review=ok。

Round 4 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：后端 full PG `scripts/run-mail-core-tests.sh run` → 2497 passed, 2 skipped（3561.27s）；定向翻译 38 passed；前端 `npm test` 661 passed、`npx tsc -b`、`npm run build`、`npm run lint`；模板 contract 389 passed, 1 skipped；桌面端 `npm test` 通过；敏感文档扫描 0 违规；OpenAPI `--check` 与 `openapi:check` 通过。
- 黑盒：`npm --prefix src/frontend run test:e2e` → 29 passed。
- review：Round 1 FAIL（2 important + 3 minor，均已修）；Round 2 FAIL（1 important + 2 minor，均已修）；Round 3 PASS（1 minor 已修）；Round 4 PASS（0 finding）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 翻译请求契约收敛为可见纯文本片段 + 服务端生效限额 + 固定 `zh-CN`；移除 `translation_target_lang` 并迁移清理存量键；Latin 文本在无可用 LanguageDetector 时回退服务端；前端按码点限额分块、单段切分与超时余量已实现。
- 遗留：无；未登记新 pending/finding。Round 1 的 URL/验证码保护顺序、整次翻译总预算与超时接线已修复并重验。

### 长期文档闭环

已在 `docs/specs/inbox_ui_and_search.md` front matter `tasks` 登记 `t110`，并更新翻译路径契约。无正式 spike；本 task 未产生需要 follow-up 的 finding。
