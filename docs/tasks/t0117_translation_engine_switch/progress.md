---
tid: "t0117"
slug: "translation_engine_switch"
title: "翻译引擎开关（自动/浏览器/服务端）"
kind: "entry"
created_at: "2026-12-05T23:58:40+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0117_translation_engine_switch"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "6af8e2dcaddc209c70ced3398b90da99ce6007e0"
spec_source_sha: "6af8e2dcaddc209c70ced3398b90da99ce6007e0"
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

- 后端：公开设置新增 `translation_engine`（`auto`/`browser`/`server`，缺省 `auto`），`get_public_settings` 对缺省值补 `auto`，`update_public_settings` 拒绝非法值。
- 前端：设置页翻译卡片新增「翻译引擎」下拉，沿用卡片草稿与保存隔离；阅读器读取 `queryKeys.settings` 得到偏好并传给 `translateSegments`。
- 分流：`server` 跳过浏览器 `Translator` 直接走服务端；`browser` 只在端侧成功时返回，端侧不可用直接报错且不发服务端请求；`auto` 维持浏览器优先、失败回退。
- 黑盒首轮发现阅读器新设置查询对缺失 `settings` 字段会抛错，导致阅读器内容整体不渲染；改为可选链并在 `tests/e2e/stubApi.ts` 补齐 `/api/settings` 响应形状，复跑 E2E 全绿。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-06T00:20:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0117_gen_f0001|important|已修|设置未就绪时进入翻译；现在按 `settingsQuery.isSuccess` 构造引擎，未就绪时按钮加载中禁用，读取失败时点击给出明确错误并重取，不再静默按 `auto` 分流。|`src/frontend/src/components/MessageReader.tsx`|
|t0117_gen_f0002|minor|已修|`server` 引擎未配置时改用服务端专用提示，不再复用浏览器文案。|`src/frontend/src/lib/translationProvider.ts`|
|t0117_gen_f0003|minor|已修|spec 删除“端侧失败一律回退”的旧描述，明确只有 `auto` 回退。|`docs/specs/inbox_ui_and_search.md:24`|
|t0117_gen_f0004|minor|已修|补齐设置页已保存非默认值显示/保存回显、`browser` 成功路径、`server` 未配置提示的测试。|`SettingsModal.test.tsx` / `translationProvider.test.ts` / `MessageReader.test.tsx`|

### Round 1 处置后全量复验

- 前端 `npm test` 60 files / 685 passed；中间两次全量复跑出现既有计时型 flaky（Sidebar 未读徽标、MessageReader 详情 alert），单测与最终全量均通过，未改断言。
- `npm run lint`、`npx tsc -b`、`npm run build` 通过；后端 `scripts/run-mail-core-tests.sh unit` 1937 passed / 655 skipped；DB 用例通过；E2E 32 passed；契约 400 passed / 1 skipped；敏感扫描 0 违规。

### Round 2 (2026-12-06T00:36:00+08:00)

Round 2 零 finding。首轮 4 条 finding 全部复核为已消除，AC-001 ~ AC-005 全部 `TICK-VALID`，verdict PASS。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：后端 `scripts/run-mail-core-tests.sh unit` 1937 passed / 655 skipped；`test_pg_run.py run --no-cov -k settings_api_persists_translation_engine` passed；前端 `npm test` 60 files / 685 passed，`npm run lint` 0 warnings，`npx tsc -b` 通过，`npm run build` 通过；模板契约 400 passed / 1 skipped；敏感文档扫描 43 files 0 违规。
- 黑盒：`npm --prefix src/frontend run test:e2e` 32 passed。
- review：Round 1 FAIL（1 important / 3 minor）全部已修；Round 2 PASS，0 新 finding，AC 5/5 TICK-VALID
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 新增 `translation_engine` 公开设置与设置页引擎选择；阅读器按 `auto` / `browser` / `server` 分流，设置未就绪时拒绝翻译。无遗留 finding。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
