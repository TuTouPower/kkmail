# Task review t110（reviewer_focus: 代码）

- task：`t110_translation_pipeline_contract`
- spec：`docs/tasks/t110_translation_pipeline_contract/task.md`
- diff_anchor：`ae32fae082a3912ae1a34d32e22e6c57feee1dcd`
- target：`git diff ae32fae082a3912ae1a34d32e22e6c57feee1dcd`
- round：4
- reviewed_at：2026-11-30T21:00:28+08:00

## Round 4 (2026-11-30T21:00:28+08:00)

reviewed_scope: 17b7a578df533ade

### 前轮 finding 复核（以当前 diff/代码为准，不采信处置表自述）

- `t0110_code_f0001`（Round 1, important）：仍已消除。`src/frontend/src/lib/translationProvider.ts:46-58` 保留 10 分钟总预算、客户端 5 秒余量与 200 批上限；`:186-207` 在发请求前拒绝超批并按剩余预算缩短单批超时；`translationProvider.test.ts:154`（预算耗尽）与 `:206-230`（31 秒不中止、35 秒归类 timeout、31 秒慢响应成功）覆盖。
- `t0110_code_f0002`（Round 1, important）：仍已消除。`translationProvider.ts:183-206` 先 `protectLiterals` 再 `planServerTranslation`，`mailTranslation.ts:77-107,125-138` 把 `{{KKn}}` 视为原子；`translationProvider.test.ts:173` 断言 URL/验证码不原文外发并按原值回填。
- `t0110_code_f0003`（Round 1, minor）：仍已消除。`docs/blueprint/conventions.md:284` 无真实控制字符，`\t`/`\n`/`\r` 为可读转义文本，与 `src/mail_core/translation_contract.py:21` 的允许集合一致。
- `t0110_code_f0004`（Round 2, important）：已消除。`mailTranslation.ts:78-107` 的 `collectTokenSpans` 只识别 `{{KK<数字>}}`，普通 `{{...}}` 不再被当 token；未闭合 `{` 为单指针前移（`:81-90,104`），无内层回扫。`mailTranslation.test.ts:103,110` 覆盖普通花括号与 20 万未闭合 `{`，本轮全量前端测试通过。
- `t0110_code_f0005`（Round 2, minor）：已消除。`collectTokenSpans` / `chooseCut` / `avoidTokenSplit` 已拆分（`:78,110,125`），`splitLongSegment`（`:146-179`）主循环近似 McCabe 约 8，均低于 15 阈值。
- `t0110_code_f0006`（Round 2, minor）：已消除。`src/mail_core/api/mail.py:660` docstring 固定 `Simplified Chinese (zh-CN)`；`schemas/openapi.json` 与 `schema.ts` 同步重生成，本轮 `export_openapi.py --check`（48 paths）与 `npm run openapi:check` 均通过。
- `t0110_code_f0007`（Round 3, minor）：已消除。`src/frontend/src/lib/mailTranslation.ts:140-145` 现为 "Boundary whitespace is pulled into gaps and restored by stable gap index, preserving layout; internal whitespace stays in the core text."，与实现一致：段首/切点尾部空白进入 `gaps`（`:157-175`），core 内部空白原样保留。`mailTranslation.test.ts:124-130` 的边界空白断言继续成立。
- 本轮增量核对：Round 3 报告（20:48:12）之后仅 `src/frontend/src/lib/mailTranslation.ts`（20:50:32，docstring）与 `progress.md`（20:50:40，流程记录）变更，其余交付文件 mtime 均早于该时间；diff 内容未发现其他变化，未引入新逻辑。
- 修复回归扫描：未发现 Round 3 修复引入回归。前端全量 661 passed、后端翻译/配置定向 52 passed 均实测通过；拆分段回填、token 原子性、空白三态、超时余量断言保持通过。

### Findings

本轮无新 finding（0 条）。

### 结论

- 前轮 finding 复核：f001–f007 全部已消除；f007 为纯注释修正，已与实现对齐，无行为变化；未发现修复引入回归。
- 本轮新发现：0 条。
- 未进表的提示：
    - `src/mail_core/api/mail.py` 1118 行（>800 实现源码阈值），本 task 净增约 20 行（limits 端点与 DTO）；属既有大文件继续小幅增长，按规则只在结论提示。
    - `src/frontend/src/components/MessageReader.tsx` 849 行（>800），本 task 净减 2 行，不触发出 finding 条件。
    - 圈复杂度：`splitLongSegment` 约 8、`planServerTranslation` 约 8、`translateSegments` 约 9，均低于 15 阈值。
    - 低优先观察（不进 finding 表）：`PlannedUnit.partIndex`（`translationProvider.ts:62,108`）当前无读取点，属可清理字段，无行为影响。
    - 未发现范围外模块改动、新增未使用 import 或注释掉的代码。
- 总体判断：最终 diff 相对 Round 3 仅含 f007 注释修正，前轮全部 critical / important 已闭环且无回归，本轮 0 finding，可 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/mail_core/test_translation_service.py:111-152` 覆盖引用前缀/尖括号/空白恒等/`\t\n\r` 保留/6 类 C0/C1 拒绝；`test_translation_api.py:124` 断言 `["> quoted","   ","a < b"]` 返回 200 且空白原位；`src/frontend/src/lib/mailTranslation.ts:25-47` 跳过纯空白/隐藏节点，写回仍用 `textContent`（`:59-61`）；`mailTranslation.test.ts:16` 与定向 52 passed 实测通过。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/lib/translationProvider.ts:183-220` 按服务端生效限额分块、空白恒等、切分回填、失败不返回部分结果；`translationProvider.test.ts:92-155` 覆盖限额分块、>500 段分批、非 BMP、恰好边界、取消、200 批上限与预算耗尽；`mailTranslation.test.ts:96-130` 覆盖码点切分与 gap 回填；前端 661 passed 实测通过。
- AC-0003：TICK-VALID，re_verified。非历史文档 grep 仅剩迁移与测试断言；`PUBLIC_SETTING_KEYS`/`TRANSLATION_SETTING_KEYS` 已移除该键，写入 400（`test_settings_store.py:54`、`test_translation_api.py:193`）；迁移 `20261130_0010` 删除存量键，Alembic 实测 `heads=['20261130_0010']`；`src/mail_core/translation/service.py:137-138,198,260` 固定 `zh-CN`，`browserTranslation.ts:64` 固定 `zh`。
- AC-0004：TICK-VALID，re_verified。`browserTranslation.ts:108-133` 仅在 detector `available` 时 create，`downloadable` 不触发下载；拉丁文本回落 `null` 转服务端；`browserTranslation.test.ts:69-94` 覆盖 available/downloadable/无 API 三态，`:98-107` 断言自测 en→zh 且带独立阅读页提示，`:152-183` 保留 Translator 下载契约；`translationProvider.test.ts:82` 覆盖拉丁回退服务端。
- AC-0005：TICK-VALID，re_verified。`translation_contract.py:40-61` 与环境/DB 共用 `parse_translation_max_chars` / `parse_translation_timeout_s`（1–600 秒），`config/models.py:205-213` 与 `settings_store.py:129-141` 同时调用；`translationProvider.ts:44-58,192-207` 定义 `server+5s` 单批等待与 10 分钟/单批上限取大者的总预算；`translationProvider.test.ts:198-243` 实测 31 秒不中止、35 秒归类 timeout、31 秒慢响应成功；`test_config.py:107-120` 边界实测通过。
- AC-0006：TICK-VALID，trust_prior。`tests/mail_core/test_translation_api.py:93-101` 的替换已改为 `lambda config=None, **kwargs` 并匹配 `TranslationService(config=...)`，本轮 `KKMAIL_TEST_MODE=unit` 定向收集 52 passed / 9 skipped 证明签名与收集可用；全 PG 2497 passed 依赖 `progress.md` 实施侧记录，本轮无测试 PG 凭据，未独立重跑。
- AC-0007：TICK-VALID，trust_prior。本轮独立重跑前端 `npm test`（60 files / 661 passed）、`npx tsc -b`、`npm run lint`、`export_openapi.py --check` 与 `npm run openapi:check` 均通过；后端完整 PG 套件、桌面端测试与 E2E 依赖 `progress.md` 实施侧记录，本轮未独立重跑。

coverage = 5 / 7

verdict: PASS
