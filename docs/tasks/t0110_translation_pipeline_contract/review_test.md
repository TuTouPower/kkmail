# Task review t110（reviewer_focus: 测试）

- task：`t110_translation_pipeline_contract`
- spec：`docs/tasks/t110_translation_pipeline_contract/task.md`
- diff_anchor：`ae32fae082a3912ae1a34d32e22e6c57feee1dcd`
- target：`git diff ae32fae082a3912ae1a34d32e22e6c57feee1dcd`
- round：2
- reviewed_at：2026-11-30T20:22:20+08:00

## Findings

### t0110_test_f0003 - AC-0005 客户端超时余量仍无有效自动化证据

- 严重度：important
- 锚点：AC-0005「配置为允许上限且服务端在接近上限时返回结果，客户端不会提前中止」
- 位置：`src/frontend/src/lib/translationProvider.test.ts:206`（用例 `does not use the old 30s client default and classifies a client timeout explicitly`）；对照 `src/frontend/src/api/client.ts:66` 的 `DEFAULT_TIMEOUT_MS = 30_000`
- 问题：该用例在 31 秒时只断言 `translateBodies` 有 1 条（请求已发出，无论是否已 abort），直到 36 秒才断言错误 `kind: 'timeout'`。若把 `translateSegments` 的 `timeoutMs: Math.min(clientTimeoutMs(limits.timeout_s), remainingMs)` 删掉或改成 `limits.timeout_s * 1000`，`postJson` 会落到 30 秒默认超时，请求在 31 秒前已 abort，`classifyServerFailure` 仍返回 `timeout`，本用例依旧通过。它不能证明“客户端在服务端时限 + 5 秒余量内不提前中止”，与用例名及 `progress.md:62` 的“31 秒不中止”声明不符。`translationProvider.test.ts:198-203` 的纯函数用例只验证 `clientTimeoutMs` 算术，不验证实际接线值。
- 建议：在 31 秒断言 promise 尚未 settle（或 spy `translateMessage`/`postJson` 收到 `timeoutMs === 35_000`），再让响应在 31 秒返回并断言成功；35 秒后才断言 `kind: 'timeout'`。这样删掉余量接线或退回 30 秒默认会红。

## 结论

- 前轮 finding 复核：
    - `t0110_test_f0001`（minor）：**修不彻底**。`src/frontend/src/lib/translationProvider.test.ts:206` 新增用例覆盖了 timeout 分类分支和“请求已发出”，但未证明 `timeoutMs` 使用了 `clientTimeoutMs`；删除传参照样绿，Round 1 指出的“删掉 `timeoutMs` 传参仍全绿”仍成立。本轮以 `t0110_test_f0003`（important）继续跟踪。
    - `t0110_test_f0002`（minor）：**已消除**。`src/frontend/src/lib/translationProvider.test.ts:228` 让第 2 批返回 502，断言整体 reject 且两批都发出；`translateSegments` 循环内只累积结果、失败即抛，不返回部分结果；Reader 单批 502 用例继续断言原文保留。
- 改测方向复核：无“迁就实现”的改测。`MessageReader.test.tsx:1376` 的 502 文案更新对应 AC-0005 分类错误契约；`browserTranslation.test.ts` 由同步启发式改为异步 LanguageDetector 三态对应 AC-0004/t105；`test_translation_api.py` 的 markup 拒绝改为尖括号/引用/空白接受对应 AC-0001；`test_config.py` 的 `translation_target_lang` 断言改为 `not hasattr` 对应 AC-0003；`_patch_service` 的 lambda 签名对应 AC-0006。均为规格变化或签名修复，不是追随当前实现输出。
- 本轮新发现：1 条（important）。
- 未进表的提示：
    - Provider 未直接测 `max_segments=500` 下 501 段的完整翻译；服务端 500/501 与 provider 的 5 段/2 段分批已覆盖多批路径，属可选加强。
    - `restoreLiterals` 去掉 `trim()` 后没有专门的“字面量前后空白保留”断言；`splitLongSegment`/`joinLongSegment` 的 gap 用例间接覆盖。
    - `fetchTranslationLimits` 的失败/404 路径未测。
    - `checkBrowserTranslation` 在 detector API 缺失时的提示文案未单独断言。
    - 本轮独立重跑 full frontend 658 passed、定向 4 个前端文件 100 passed、后端 `test_translation_service.py`/`test_config.py` 35 passed、敏感文档扫描 0 违规；full PG 2497 passed/2 skipped 与 e2e 29、desktop、template contract 389 passed/1 skipped 采信实施侧 JUnit `f87ebe77850c4b1e9359f09e80c29f63` 与命令回执，未由本轮重跑。
- 总体判断：`f003` 使 AC-0005 的“客户端不会提前中止”缺少有效自动证据，本轴不能 PASS。
- 系统性 follow-up：无。

## Round 2 (2026-11-30T20:22:20+08:00)

reviewed_scope: ec1e4e52b0561575

### 前轮 finding 复核

- `t0110_test_f0001`：修不彻底；新增用例无法区分 30 秒默认超时与 35 秒余量，转 `t0110_test_f0003` 跟踪。
- `t0110_test_f0002`：已消除；第 2 批 502 用例断言整体 reject 且无部分结果。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/mail_core/test_translation_service.py` 的引用/尖括号/空白恒等/控制字符/`\t`/`\n`/`\r` 用例与 `test_translation_api.py::test_translate_endpoint_accepts_quotes_angle_brackets_and_blank_segments` 通过；`mailTranslation.test.ts` 的空白节点跳过、可见文本提取与 `textContent` 写回用例通过；定向后端 35 passed。
- AC-0002：TICK-VALID，re_verified。`translationProvider.test.ts` 覆盖按生效段数/码点字符上限分块、空白跳过、非 BMP、恰好边界、超限切分回填、abort 与第 2 批 502 不返回部分结果；`mailTranslation.test.ts` 覆盖切分/gap 回填；服务端 500/501 段与码点边界用例通过。
- AC-0003：TICK-VALID，re_verified。`test_config.py`/`test_settings_store.py` 验证环境变量/公开白名单拒绝与 `not hasattr`；`test_translation_api.py` 的 PUT 400 与迁移清理用例在 full PG JUnit 通过；`rg` 确认运行时源码、active spec、`.env.example` 无该键。
- AC-0004：TICK-VALID，re_verified。`browserTranslation.test.ts` 覆盖 detector available/downloadable/缺失三态、`create` 不调用、Latin 回退、非拉丁脚本兜底、`zh` 目标与已知语言对下载契约；`translationProvider.test.ts` 覆盖 Latin 回退服务端；`checkBrowserTranslation` 断言 en→zh 与阅读页独立提示。
- AC-0005：TICK-VOID，re_verified。环境/DB 共用 1–600 秒校验、总预算（10 分钟/200 批）与 422/502/503/timeout 分类有测试；但 `translationProvider.test.ts:206` 的余量用例在 31 秒只断言请求已发出，30 秒默认超时同样通过，无法证明“客户端不会提前中止”（`t0110_test_f0003`）。
- AC-0006：TICK-VALID，re_verified。`test_translation_api.py` 的 `TranslationService(config=...)` 替换已匹配且全部用例出现在 full PG JUnit（0 failed）；本轮定向 `test_translation_service.py`/`test_config.py` 35 passed；前端 LanguageDetector 三态与不触发下载用例通过。
- AC-0007：TICK-VALID，re_verified。本轮独立重跑 full frontend 658 passed、定向 100 passed、敏感扫描 0 违规；full PG JUnit `f87ebe77850c4b1e9359f09e80c29f63` 2497 passed/2 skipped、e2e 29、desktop、template contract 389 passed/1 skipped 采信实施侧证据。

coverage = 6 / 7

verdict: FAIL

## Round 3 (2026-11-30T20:43:30+08:00)

reviewed_scope: 4551d035837eb382

### 前轮 finding 复核

- `t0110_test_f0001`（minor，Round 1）：已消除。`src/frontend/src/lib/translationProvider.test.ts:206-228` 在 31 秒断言 `settled === false`，36 秒才断言 `kind: 'timeout'`；若 `translateMessage` 仍走 `src/frontend/src/api/client.ts:66` 的 30 秒默认超时，31 秒处 promise 已 settle，用例必红。
- `t0110_test_f0002`（minor，Round 1）：保持已消除。`translationProvider.test.ts:245-257` 在第 2 批返回 502 时断言整体 reject，且两批请求均发出、不返回部分结果。
- `t0110_test_f0003`（important，Round 2）：已消除，非假绿。`translationProvider.test.ts:206-228` 验证 31 秒内不 settle；`:230-243` 验证 31 秒慢响应成功（30 秒默认超时会 abort 使该用例红）；`:198-204` 固定 `clientTimeoutMs(600)=605_000` 且大于 600_000。删掉 `src/frontend/src/lib/translationProvider.ts:206` 的 `timeoutMs` 接线或退回 30 秒默认，两处集成用例均会失败。
- 未发现前轮 finding 被换形式弱化。

### 改测方向复核

无新改测。既有改测（`MessageReader.test.tsx:1379` 的 502 文案、`browserTranslation.test.ts` 的 LanguageDetector 三态、`test_translation_api.py` 的尖括号/空白接受、`test_config.py` 的 `not hasattr`、`_patch_service` 签名）均对应 Round 2 已记录的规格变化或签名修复。

### 本轮新发现

0 条。

### 未进表的提示

- 前端集成用例只以 `timeout_s=30` 验证余量接线；600 秒上限由 `translationProvider.test.ts:198-204` 的纯函数断言覆盖。若需更强变异防护，可再加一条 600 秒配置下的慢响应用例，属可选加强。
- 本轮独立重跑：前端 full `npm test` 首轮 1 个 Sidebar 用例时序抖动（非 t110 改动文件），复跑 661 passed；定向前端 3 文件 49 passed；`npx tsc -b` 通过；后端 `test_translation_service.py`/`test_config.py`/`test_settings_store.py` 52 passed/2 skipped（unit 模式跳过 DB 用例）；模板 contract 389 passed/1 skipped；查阅 full PG JUnit `f87ebe77850c4b1e9359f09e80c29f63` 2497 passed/2 skipped，38 条翻译相关用例 0 failed；e2e 29、desktop 与敏感扫描采信实施侧回执，未由本轮重跑。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_translation_service.py` 的引用/尖括号/空白恒等/控制字符/`\t`/`\n`/`\r` 用例与 `test_translation_api.py::test_translate_endpoint_accepts_quotes_angle_brackets_and_blank_segments` 在 full PG JUnit 通过；`mailTranslation.test.ts` 的空白节点跳过、可见文本/隐藏内容/链接目标隔离与 `textContent` 写回逃逸用例通过。
- AC-0002：TICK-VALID，re_verified。`translationProvider.test.ts` 覆盖按生效段数/码点字符上限分块、总字符超限分批、非 BMP、恰好边界、单段切分回填、取消与后批 502 不返回部分结果；`mailTranslation.test.ts` 覆盖切分 gap 回填；`test_translation_service.py` 的 500/501 段与码点边界用例通过。
- AC-0003：TICK-VALID，re_verified。`test_config.py`/`test_settings_store.py` 验证环境变量/公开白名单拒绝与 `not hasattr`；full PG JUnit 中 `test_settings_api_rejects_removed_target_lang_key`、`test_upgrade_removes_legacy_target_lang_setting` 通过；符号扫描确认运行时源码、active spec、`.env.example` 仅迁移脚本按预期引用旧键。
- AC-0004：TICK-VALID，re_verified。`browserTranslation.test.ts` 覆盖 detector available/downloadable/缺失三态、不调用 `create`、Latin 返回 null、非拉丁脚本兜底、`zh` 目标与已知语言对下载契约；`translationProvider.test.ts:82-88` 覆盖 Latin 回退服务端；`checkBrowserTranslation` 断言 en→zh 自测与阅读页独立提示。
- AC-0005：TICK-VALID，re_verified。`test_config.py` 与 `test_settings_store.py` 验证 1–600 秒同界校验；`translationProvider.test.ts:206-243` 与 `:198-204` 证明客户端 31 秒不中止、35 秒才判 timeout、600 秒上限映射 605 秒；`translationProvider.test.ts` 的总预算耗尽与 422/502/503/timeout 分类用例通过；full PG 的 limits 端点用例验证 DB 生效值。
- AC-0006：TICK-VALID，re_verified。`tests/mail_core/test_translation_api.py` 使用 `lambda config=None, **kwargs` 替换并全部出现在 full PG JUnit（0 failed）；本轮定向后端 52 passed；前端 detector 三态与不触发下载用例本轮 49 passed。
- AC-0007：TICK-VALID，re_verified。本轮复跑前端 full 661 passed、定向 49 passed、`tsc -b`、模板 contract 389 passed/1 skipped；full PG JUnit 2497 passed/2 skipped、e2e 29 与 desktop/敏感扫描/OpenAPI 回执与本轮前端门禁一致。

coverage = 7 / 7

verdict: PASS

## Round 4 (2026-11-30T20:58:08+08:00)

reviewed_scope: 17b7a578df533ade

### 前轮 finding 复核

- `t0110_test_f0001`（minor，Round 1）：仍已消除。`src/frontend/src/lib/translationProvider.test.ts:206-228` 在 31 秒断言 `settled === false`，36 秒才断言 `kind: 'timeout'`；若退回 `src/frontend/src/api/client.ts:66` 的 30 秒默认超时，31 秒处 promise 已 settle，用例必红。本轮文件未改动，全量前端 661 passed。
- `t0110_test_f0002`（minor，Round 1）：仍已消除。`translationProvider.test.ts:245-257` 第 2 批返回 502 时断言整体 reject，且两批请求均发出、不返回部分结果。
- `t0110_test_f0003`（important，Round 2）：仍已消除，非假绿。`translationProvider.test.ts:198-204` 固定 `clientTimeoutMs(600) === 605_000` 且大于 600_000；`:206-228` 验证 31 秒不 settle；`:230-243` 验证 31 秒慢响应成功，30 秒默认超时会 abort 使该用例失败。本轮全量前端复跑通过。
- 未发现前轮 finding 被换形式弱化；测试文件本轮零改动。

### 改测方向复核

无。相对 Round 3 仅 `src/frontend/src/lib/mailTranslation.ts` 变动（mtime 20:50:32，`splitLongSegment` docstring 改为「Boundary whitespace…internal whitespace stays in the core text」），与 Round 3 code review `t0110_code_f0007` 的建议一致；其余 32 个交付路径最后修改均 ≤20:32:52，无测试文件或断言被同步改动，不存在「迁就实现」的改测。

### 本轮新发现

0 条。

### 未进表的提示

- 交付 diff 除 `mailTranslation.ts` docstring 外无其他变动：全量文件 mtime 扫描与 `git status --short` 均无新增/隐藏交付文件；Round 3 前的旧文件内容未入 Git 对象库，无法逐字反证旧 docstring 文本，但该文件本轮唯一用途是注释修正，行为由全量测试复跑兜底。
- 危险模式扫描（`.skip`/`.only`/`eslint-disable`/`@ts-ignore`/`# type: ignore`/注释 expect/恒真断言）：本轮 diff 无命中。`translationProvider.test.ts:127-136` 的取消用例用 `rejects.toBeDefined()` 只验证 reject、不区分错误类别；该用例标题与 AC-0002 只要求取消不产生半写结果，且同文件 502 用例已验证失败类别，属可选加强而非缺陷。
- 本轮独立重跑：前端 full `npm test` 60 files / 661 passed（含 openapi:check 与 css:check）、`npx tsc -b`、`npm run build`、`npm run lint`、模板 contract 389 passed/1 skipped、桌面端 `npm test`、敏感扫描 38 files 0 违规、e2e 29 passed；后端定向 `test_translation_service.py`/`test_config.py`/`test_settings_store.py` 52 passed/2 skipped。full PG 未重跑，查证 JUnit `f87ebe77850c4b1e9359f09e80c29f63`：2499 testcase、2497 passed、2 skipped、0 failure/error，含 `test_translation_api.py` 7 例与 `test_translation_service.py` 26 例 0 失败。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_translation_service.py:107-153` 的引用/尖括号/空白恒等/控制字符/`\t\n\r` 用例与 `test_translation_api.py:124` 的 `["> quoted","   ","a < b"]` 200 用例在 full PG JUnit 0 失败；`mailTranslation.test.ts:16-20` 跳过空白节点、`:21-50` 可见文本与 `textContent` 写回逃逸用例本轮前端全量通过；定向后端 52 passed。
- AC-0002：TICK-VALID，re_verified。`translationProvider.test.ts:97-135` 覆盖生效段数/码点字符限额分块、空白跳过、多批、非 BMP 精确边界、单段切分回填、跨批取消；`:245-257` 覆盖后批 502 不返回部分结果；`mailTranslation.test.ts:81-131` 覆盖句子/空白切分、普通花括号、20 万未闭合花括号与 token 原子性；本轮全量前端 661 passed，服务端 500/501 与码点边界用例 0 失败。
- AC-0003：TICK-VALID，re_verified。`rg` 扫描 `src/mail_core`、`src/frontend`、`config`、active spec 与 conventions 无 `translation_target_lang`/`MAIL_CORE_TRANSLATION_TARGET_LANG`（仅迁移脚本按预期引用）；`config/.env.example` 无该键；`test_config.py:107` 断言 `not hasattr`、`test_settings_store.py:31,54` 断言白名单不含该键且写入被拒；full PG JUnit 中 `test_settings_api_rejects_removed_target_lang_key`、`test_upgrade_removes_legacy_target_lang_setting` 0 失败；本轮定向 52 passed。
- AC-0004：TICK-VALID，re_verified。`browserTranslation.test.ts:53-95` 覆盖非拉丁脚本检测、Latin 不猜 `en`、detector available 才用、downloadable/缺失不 `create` 且回退；`:97-127` 覆盖 `checkBrowserTranslation` 的 en→zh 自测、阅读页独立提示、API 缺失与语言对不可用三态；`:129-223` 覆盖已知语言对下载与 hung API 回退；本轮全量前端通过。
- AC-0005：TICK-VALID，re_verified。`test_config.py:107-120` 与 `test_settings_store.py:35-45` 验证 env/DB 共用 1–600 秒、1–2000000 字符校验；`translationProvider.ts:204-206` 的 `timeoutMs = min(clientTimeoutMs(server), remainingMs)` 接线与 `translationProvider.test.ts:198-243` 的 600 秒→605 秒、31 秒不中止、35 秒 timeout、31 秒慢响应成功一致；定向后端 52 passed、全量前端 661 passed。
- AC-0006：TICK-VALID，re_verified。`tests/mail_core/test_translation_api.py:93-96` 已改为 `lambda config=None, **kwargs` 匹配 `TranslationService(config=...)`；full PG JUnit 中该文件 7 例（含 limits 端点与迁移清理）0 失败、`test_translation_service.py` 26 例 0 失败；本轮定向单元 52 passed/2 skipped 证明收集与签名可用。
- AC-0007：TICK-VALID，re_verified。本轮独立重跑前端 full 661 passed + `tsc -b` + `build` + `lint`、模板 contract 389 passed/1 skipped、桌面端、敏感扫描 0 违规、e2e 29 passed；full PG JUnit `f87ebe77…` 2499 例 2497 passed/2 skipped/0 failure 经查证（未重跑，仅前端注释变更）。

coverage = 7 / 7

verdict: PASS
