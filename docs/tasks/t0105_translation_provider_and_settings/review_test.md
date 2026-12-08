# Task review t105（reviewer_focus: 测试）

- task：`t105_translation_provider_and_settings`
- spec：`docs/tasks/t105_translation_provider_and_settings/task.md`
- diff_anchor：`50ece14af584ef42d6e361d80149cdb223d8545b`
- target：`git diff 50ece14af584ef42d6e361d80149cdb223d8545b`
- round：1
- reviewed_at：2026-11-30T05:24:14+08:00

reviewed_scope: 2d71a9ffc7aa2394

## Findings

### t0105_test_f0001 - 未配置提示断言只覆盖新文案前缀，AC-0003 可操作指引无任何测试

- 严重度：important
- 锚点：AC-0003（服务端点未配置时须显示「在哪里配置或改用支持的浏览器」的可操作指引）；差距：测试只断言新文案第一句，指引缺失时仍 PASS
- 位置：`src/frontend/src/components/MessageReader.test.tsx:1382`（`offers retry on failure and an inline notice when translation is not configured (t103 AC-0007)`）；生产文案 `src/frontend/src/components/MessageReader.tsx:456`
- 问题：diff 把旧断言 `toContain('当前浏览器不支持端侧翻译，且部署未配置翻译服务。')` 就地改成 `toContain('端侧翻译不可用，且未配置翻译服务。')`，后者只是生产文案 `端侧翻译不可用，且未配置翻译服务。可在「设置 → 通用 → 翻译服务」填写端点与模型后重试，或在支持端侧翻译的浏览器中使用。` 的前缀。全仓无任何测试断言「设置 → 通用 → 翻译服务」或「支持的浏览器」。若实现只保留第一句、删掉指引，该用例仍绿，AC-0003 的核心要求不成立。属于「就地把旧测试预期改成当前实现输出」+ 弱化断言。
- 建议：在该用例按 AC-0003 断言可观察的指引文本，例如同时 `toContain('设置 → 通用 → 翻译服务')` 与 `toContain('支持的浏览器')`，不要以新实现的文案前缀作为预期。

## 结论

- 前轮 finding 复核：Round 1，无。
- 改测方向复核：有 1 处「迁就实现」的改测，见 t0105_test_f0001。其余改测合法：`MessageReader.test.tsx` 选择器 `[data-ui=MR14] button` → `[data-ui=MR14]` 对应 MR14 由 span 包装改为工具栏按钮自身（AC-0005），`title` 替代 `textContent` 对应图标按钮状态表达；`browserTranslation.test.ts` 把 `'available'` 改成 `'downloadable'` 是移除假绿而非迁就；`translationProvider.test.ts:45-52` 的 `'available'` 仅用于路由成功态，不替代下载路径覆盖。
- 本轮新发现：1 条
- 未进表的提示：
    - AC-0001/002 的 UI 进度展示（`src/frontend/src/components/MessageReader.tsx:525` 的「正在下载语言包 X%」）未做组件断言，仅 `src/frontend/src/lib/browserTranslation.test.ts:90-96` 验证进度回调到达生产逻辑；属可选覆盖扩展。
    - AC-0004 的模型/凭据引用字段保存、以及 `src/mail_core/api/mail.py:649` 读取 DB 覆盖的接线未单独测试，现由表单端点 PUT、settings 校验、`translation_config_from_settings` 单测间接支撑；属可选覆盖扩展。
    - AC-0005 的「MR11 左侧、36×36 同一动作原语」未做位置/样式断言，现由 `[data-ui=MR14]` 按钮可点击与 `tests/e2e/reader_toolbar.spec.ts` 的 360px 工具栏几何门禁间接支撑；属可选覆盖扩展。
    - AC-0009 为 `[deploy]`，按 t103 先例 trust_prior；`docs/tasks/t105_translation_provider_and_settings/progress.md:34` 明确未产出真实浏览器冒烟脱敏文件，与可测试性声明「保留脱敏结果」有差距，建议合并前人工抽查。
- 总体判断：1 条 important 未解决、AC-0003 TICK-VOID，FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.test.ts:74-96` 对 `downloadable`/`downloading` 断言 `create` 调用 1 次 + `translate` 调用 1 次 + 进度回调 `loaded=0.4`，旧守门 `availability !== 'available'` 下必失败；`src/frontend/src/components/MessageReader.test.tsx:1290-1302` 以 downloadable stub 断言端侧译文且 `translateCalls` 为 0。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.test.ts:79-87` 覆盖 `downloading` 状态不返回 null 且触发 create+translate，进度反馈在 `:90-96` 被断言。
- AC-0003：TICK-VOID，re_verified。`src/frontend/src/lib/translationProvider.test.ts:54-65` 真实覆盖 unavailable→server 回退与 503→`TranslationNotConfiguredError`；但 `src/frontend/src/components/MessageReader.test.tsx:1382` 只断言新文案前缀，AC-0003 要求的可操作指引全仓无测试（见 t0105_test_f0001）。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/SettingsModal.test.tsx:180-195` 断言端点经 PUT `/api/settings` 落库；`tests/mail_core/test_settings_store.py:25-44` 验证翻译键白名单、凭据引用非 secret 与取值校验；`tests/mail_core/test_translation_service.py:235-253` 验证 env 配置被运行时覆盖。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.test.tsx` 全部翻译用例改用 `[data-ui=MR14]` 直接定位按钮并点击，`tests/e2e/smoke.spec.ts:270-271` 同一定位器点击；按钮位于工具栏操作槽（生产 `src/frontend/src/components/MessageReader.tsx:518-537`）。位置/样式细节未单独断言，列入未进表的提示。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.test.tsx:1275-1288`、`:1348-1367` 断言 `title` 含「翻译中」、loading 期间原文仍可见、重复点击仅 1 次请求，`:1378` 断言 error 态 `title=重试翻译`、`:1287` 断言 disabled 复位。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.test.tsx:1386-1429` 覆盖切信晚到响应丢弃、原文/译文切换、图片授权保持与深浅色视图保持。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.test.ts:74-96`、`src/frontend/src/components/MessageReader.test.tsx:16-29` 已把 stub 成 `'available'` 的假绿改成 downloadable 真实语义，新用例在旧守门代码上返回 null 而失败；`src/frontend/src/lib/translationProvider.test.ts:45-52` 的 `'available'` 只用于路由成功态。
- AC-0009：TICK-VALID，trust_prior。`[deploy]` 项依赖真实桌面浏览器与在线服务端点，按 t103 先例采信 `docs/tasks/t105_translation_provider_and_settings/progress.md:34`、`:54`、`:55` 的部署声明，`tests/e2e/smoke.spec.ts:248-288` 的回退路径 E2E 与 `tests/mail_core/test_translation_service.py:183-232` 的协议级冒烟；未产出真实浏览器脱敏文件，建议合并前人工抽查。

coverage = 8/9

verdict: FAIL

## Round 2 (2026-11-30T05:31:51+08:00)

- round：2
- target：`git diff 50ece14af584ef42d6e361d80149cdb223d8545b`
- reviewed_at：2026-11-30T05:31:51+08:00

reviewed_scope: 9302283195b68be6

## Findings

Round 2 零 finding。

## 前轮 finding 复核

- t0105_test_f0001（important，已消除）：`src/frontend/src/components/MessageReader.test.tsx:1382-1384` 现除新文案前缀外，新增两条断言：`toContain('设置 → 通用 → 翻译服务')` 与 `toContain('支持端侧翻译的浏览器')`。二者与生产 `src/frontend/src/components/MessageReader.tsx:456` 的 `可在「设置 → 通用 → 翻译服务」填写端点与模型后重试，或在支持端侧翻译的浏览器中使用。` 精确对应；若从生产文案删掉指引，该用例必失败。Round 1 的 AC-0003 TICK-VOID 据此改判 TICK-VALID。

## 结论

- 前轮 finding 复核结论：f001 已消除（详见上）。Round 1 其它测试结论无回归：`browserTranslation.test.ts` 的 downloadable/downloading→create+进度用例、`translationProvider.test.ts` 的浏览器/服务端分流与 503 分类、`test_settings_store.py` 的白名单与校验、`test_translation_service.py` 的运行时配置覆盖、`SettingsModal.test.tsx` 的 PUT body 断言、`smoke.spec.ts` 的回退路径与 CSP/片段边界断言均保留且成立；独立重跑 4 个前端用例文件 97 用例全绿。
- 改测方向复核：本轮无新增改测；Round 1 认定的唯一「迁就实现」改测（f001）已按可操作指引文本修正，其余 `[data-ui=MR14] button`→`[data-ui=MR14]`、`textContent`→`title` 对应按钮迁至工具栏与图标按钮状态表达（AC-0005/006），`getByRole('button', { name: '翻译' })`→`[data-ui=MR14]` 对应 aria-label 变更，均为合法改测。
- 本轮新发现：0 条
- 未进表的提示：与 Round 1 一致——AC-0001/002 的 UI 下载进度数字未做组件断言、AC-0004 模型/凭据字段保存与 `mail.py` 覆盖接线由间接测试支撑、AC-0005 位置/样式细节未单独断言、AC-0009 未产出真实浏览器脱敏文件；均属可选覆盖扩展，非阻断。
- 总体判断：前轮唯一 important 已消除，AC-0001~AC-0009 全部 TICK-VALID，PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.test.ts:79-96` 对 downloadable/downloading 断言 `create` 1 次 + `translate` 1 次 + 进度 `loaded=0.4`，`src/frontend/src/components/MessageReader.test.tsx:16-29` 以 downloadable stub 断言端侧译文且 `translateCalls` 为 0；旧守门代码上必失败。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.test.ts:79-87` 覆盖 downloading 触发 create+translate 并返回译文，`:90-96` 验证进度回调；无「返回 null 放弃」断言残留。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/lib/translationProvider.test.ts:54-65` 覆盖 unavailable→server 回退与 503→`TranslationNotConfiguredError`；`src/frontend/src/components/MessageReader.test.tsx:1382-1384` 现断言可操作指引「设置 → 通用 → 翻译服务」与「支持端侧翻译的浏览器」（f001 已修）。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/SettingsModal.test.tsx:180-195` 断言端点经 PUT `/api/settings` 且 body 为 `{ settings: { translation_endpoint: ... } }`；`tests/mail_core/test_settings_store.py:25-44` 验证翻译键白名单/校验且凭据引用非 secret；`tests/mail_core/test_translation_service.py:235-253` 验证运行时覆盖 env 默认。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.test.tsx` 全部翻译用例改用 `[data-ui=MR14]` 直接点击，`tests/e2e/smoke.spec.ts:270-271` 同一定位器；生产 `src/frontend/src/components/MessageReader.tsx:518-537` 中 MR14 位于 MR11（深色切换）之前且同用 `reader-action` 图标按钮。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.test.tsx:1280-1287`、`:1355-1360` 断言 title 含「翻译中」、loading 期间原文可见、重复点击仅 1 次请求，`:1378` 断言 error 态 title=重试翻译、`:1287` 断言 disabled 复位；生产按钮含 `aria-label="翻译邮件正文"` 与 `disabled`。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.test.tsx:1388-1409` 覆盖图片授权与深浅色视图保持，`:1411-1430` 覆盖切信晚到响应丢弃，`:1267-1272` 覆盖原文/译文切换；重跑 97 用例全绿。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.test.ts:74-88` 把旧假绿（downloadable→null）反转为 create+下载进度真实路径，旧守门代码必失败；`src/frontend/src/components/MessageReader.test.tsx:16-21` 的 stub 从 `'available'` 改为 `'downloadable'`；`src/frontend/src/lib/translationProvider.test.ts` 的 `'available'` 仅用于路由成功态。
- AC-0009：TICK-VALID，trust_prior。`[deploy]` 依赖真实桌面浏览器与在线服务端点，按 t103 先例采信 `docs/tasks/t105_translation_provider_and_settings/progress.md:34`、`:54`、`:55` 的部署声明、`tests/e2e/smoke.spec.ts:248-288` 的回退路径 E2E 与 `tests/mail_core/test_translation_service.py:183-232` 的协议级冒烟；未产出真实浏览器脱敏文件，建议合并前人工抽查。

coverage = 8/9

verdict: PASS
