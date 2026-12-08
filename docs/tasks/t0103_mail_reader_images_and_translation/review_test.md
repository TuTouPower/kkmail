# Task review t103（reviewer_focus: 测试）

- task：`t103_mail_reader_images_and_translation`
- spec：`docs/tasks/t103_mail_reader_images_and_translation/task.md`
- diff_anchor：`2efb3931a4cd259773381fc46f55fca41d950f3c`
- target：`git diff 2efb3931a4cd259773381fc46f55fca41d950f3c`
- round：1
- reviewed_at：2026-11-29T18:27:51+08:00

reviewed_scope: 7e1f8903d4c01276

## Findings

### t0103_test_f0001 - 新增 E2E 翻译测试稳定失败：端侧 API 挂起时无回退，且测试未控制浏览器 AI 边界

- 严重度：important
- 锚点：AC-0004（浏览器不支持、模型不可用或端侧失败时回退到配置的服务端点）；可观测行为缺陷：点击「翻译」后无限停在「翻译中…」且无任何出站请求
- 位置：`tests/e2e/smoke.spec.ts:249-257`；根因位 `src/frontend/src/lib/browserTranslation.ts:94`、`src/frontend/src/components/MessageReader.tsx:437`
- 问题：`npm --prefix src/frontend run test:e2e` 全量 27 项中 26 通过，唯一失败项为本 task 新增的「正文一键翻译：(t103 AC-0004 ~ AC-0008)」。`expect.poll(() => translateRequests).toHaveLength(1)` 在 5000ms 内始终为 0，失败快照显示按钮仍为「翻译中…」[disabled]。单测该用例重跑 2/2 失败，非偶发。
    - 调查：`page.on('request')` 未捕获任何 POST，Playwright trace（`1-trace.network`）确认零 `/translate` 请求。本机 Playwright Chromium 156 在 `http://127.0.0.1` origin 上 `typeof window.Translator === 'function'`、`typeof window.LanguageDetector === 'function'`，但 `Translator.availability({sourceLanguage:'en',targetLanguage:'zh'})` 3 秒探测无返回（TIMEOUT）。`translateInBrowser` 在 `browserTranslation.ts:94` 直接 `await Translator.availability(...)`，无超时/竞速保护，await 悬挂 → `MessageReader.tsx:437` 的端侧分支永不落定 → 永不进入 `translateMessage` 回退，UI 永久 loading。这正是契约要求「模型不可用时回退」的场景。
    - 测试侧同时存在边界失控：该 E2E 未在 `setupStubApi` 或用例内 stub/禁用浏览器内建 AI API，断言「必须有 1 次 `/translate` 出站」与 AC-0004「浏览器支持端侧时不向任何服务端发送正文」在支持端侧的浏览器上互斥。当前依赖运行环境的浏览器能力决定结果，交付态为红。
    - 组件测试无法暴露该缺陷：`browserTranslation.test.ts:52-64` 仅覆盖 `availability` 返回 `unavailable/downloadable/downloading` 的即时分支，`MessageReader.test.tsx:1261-1295` 仅覆盖 `availability='available'` 且 `translate` 抛错的分支；两者都 stub 成「必然 settle」，未覆盖 availability 永不 settle 的真实失败路径。故 AC-0004 的打勾只由 stub 测试支撑，真实浏览器路径失败。
- 建议：生产侧给端侧路径加有界超时（如 `Promise.race` 包裹 availability/create/translate，超时视为端侧不可用并进入服务端回退）；E2E 在 `setupStubApi` 中显式注入 `Translator`/`LanguageDetector` 缺失或可控 availability 以确定性覆盖回退路径，另保留一条端侧成功不外发的 stub 用例；在 `browserTranslation.test.ts` 新增「availability 永不 resolve → 回退」用例。最小修复方向：先让 E2E 确定性变绿并真实触达回退，再补挂起超时。

## 结论

- 前轮 finding 复核：Round 1，无前轮。
- 改测方向复核：既有测试修改均由新 AC 文案驱动（「远程图片已拦截（防追踪）」→「远程图片已拦截」、按钮改为 `.remote-image-main` 分裂按钮、发件人放行改走 `[aria-label=更多图片选项]` 菜单内的「始终加载此发件人的图片」），属「断言应有的预期」随规格更新，非迁就实现。组件测试删去的 CSP `img-src` 断言已在 E2E `tests/e2e/smoke.spec.ts:218-219` 同层保留，覆盖未丢。无其他「迁就实现」改测。
- 本轮新发现：1 条。
- 未进表的提示：
    - `tests/mail_core/test_translation_api.py` 4 项 DB 后端用例受 `_db_required`（`MAIL_CORE_DATABASE_URL`）门控，本机未设该变量而跳过；正常 PG 门禁下运行，且 `test_translation_service.py` 已在无 DB 条件下覆盖等价的生产调用/响应/渲染契约，不出 finding。
    - AC-0006 未对翻译后表格/列表逐项做深层结构断言，属可选 case 扩展（minor 范围），不出 finding。
    - 契约区 AC 文案相对基线 `2efb3931a4cd` 有变更（端侧优先 + 服务端回退），上下文区已记录 2026-11-29 用户交互讨论与「已验证结论」（`.scratch/translation_spike_result.json` 六项 PASS），按经用户确认的需求变更处理，不作为未确认变更出 finding。
    - 本轮复验实测：前端 vitest 3 文件 64/64 通过；后端 `test_translation_service.py + test_config.py` 20/20 通过；E2E 26/27 通过（新增翻译用例失败，见 f001）。
- 总体判断：交付的测试套件存在稳定红灯，且唯一真实触达端侧/回退时序的 E2E 用例失败，AC-0004 打勾缺乏真实支撑 → FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.test.tsx:663-701` 组件测试与 `tests/e2e/smoke.spec.ts:202-237`（通过）核对紧凑提示、分裂按钮、防追踪 tooltip、切信重新拦截。
- AC-0002：TICK-VALID，re_verified。`MessageReader.test.tsx:663-698` 验证箭头仅展开菜单、Escape 关闭并复位焦点、主按钮仅放行本封且 m-3 仍拦截；`:1115-1130` 验证菜单内发件人放行 POST 与菜单关闭；持久化/撤销沿用 t066 既有测试。
- AC-0003：TICK-VALID，re_verified。`MessageReader.test.tsx:680-684` 验证 Escape 与焦点恢复；E2E 通过项 `smoke.spec.ts:206-210` 验证键盘与鼠标；`reader_toolbar.spec.ts`、`mail_body_viewport.spec.ts` 几何门禁在本轮 E2E 全通过。
- AC-0004：TICK-VOID，re_verified。`tests/e2e/smoke.spec.ts:257` 稳定失败（2/2），无 `/translate` 出站且 UI 停在「翻译中…」；组件测试仅 stub 浏览器 AI 且未覆盖 availability 挂起，打勾缺乏真实路径支撑。
- AC-0005：TICK-VALID，re_verified。`MessageReader.test.tsx:1234-1255` 验证原位译文、语言标注、会话内复用（切回不再请求）；`:1378-1396` 验证切信后晚到响应不入当前邮件。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/lib/mailTranslation.test.ts:27-51` 验证结构/链接保留、恶意文本转义、纯文本分段往返；`MessageReader.test.tsx:1297-1316` 验证译文 srcdoc 保留图片目标且无 `<script>`；`test_translation_service.py:114-123` 验证 URL/验证码占位符。
- AC-0007：TICK-VALID，re_verified。`MessageReader.test.tsx:1337-1352` 验证 502 失败保留原文并「重试」、503 未配置就地说明；`:1354-1375` 验证切换译文保留图片授权与深浅色视图。
- AC-0008：TICK-VALID，re_verified。`browserTranslation.test.ts:39-57` 验证端侧不外发（fetchSpy 未调用）；`MessageReader.test.tsx:1297-1306` 验证负载不含原始 HTML/链接目标；`mailTranslation.test.ts:12-25` 验证隐藏/脚本/样式内容不提取；`test_translation_service.py:150-164` 验证错误不含正文与凭据。
- AC-0009：TICK-VALID，trust_prior。`[deploy]` 项；自动证据为 `test_translation_service.py:182-231` 真实 socket 对本地 OpenAI-compatible 服务的协议级冒烟（通过）与 `.scratch/translation_spike_result.json` 六项 PASS；真实桌面浏览器 Translator API 与服务可用性依赖运行环境（可测试性声明列为操作者所有），无法独立复验。

coverage = 8/9

verdict: FAIL

## Round 2 (2026-11-29T18:44:55+08:00)

reviewed_scope: de7a988339206964

## Findings

本轮无新增 finding。

## 结论

- 前轮 finding 复核：
    - t0103_test_f0001：**已消除**。四项修复均以 diff 与实测确认：
        1. 端侧有界超时：`src/frontend/src/lib/browserTranslation.ts:54` 设 `STEP_TIMEOUT_MS = 8000`，`withTimeout`（:57-65）包裹语言检测（:105）、`availability`（:108-111）、`create`（:116-119）与逐段 `translate`（:124），任一悬挂 8s 后 reject → `catch` 返回 null → 调用方进入服务端回退。
        2. E2E 确定性覆盖回退：`tests/e2e/smoke.spec.ts:244-247` 用 `page.addInitScript` 将 `window.Translator` / `window.LanguageDetector` 定为 `undefined`，不再依赖 runner 浏览器是否带内建 AI。翻译用例 3/3 重跑通过、完整 smoke 9/9 通过、全套 E2E 27/27 通过。
        3. 挂起回退单测：`src/frontend/src/lib/browserTranslation.test.ts:89-108` 用假定时器构造永不 settle 的 `availability`，推进 9000ms 后断言返回 null。
        4. 切信不卡 loading 组件用例：`src/frontend/src/components/MessageReader.test.tsx:1258-1271` 设服务端永不 settle、点翻译进入「翻译中…」，切走 m-3 再切回 m-1，断言按钮回到「翻译」且未 disabled；背后是 `MessageReader.tsx:344-352` 在 `selectedKey` 变化时递增 generation、abort 并清除 loading 态，非假绿。
- 改测方向复核：本轮测试改动为「让红灯变绿并真实触达回退」与补挂起/切信用例，断言未迁就当前实现；无「迁就实现」改测。
- 本轮新发现：0 条。
- 未进表的提示：前端 vitest 58 文件 620/620 通过；后端 `test_translation_service.py + test_config.py` 20/20（unit 模式）通过。危险模式扫描仅命中 `tests/mail_core/test_translation_api.py` 的 `pytest.mark.skipif(MAIL_CORE_DATABASE_URL)` 门控，Round 1 已披露且 `test_translation_service.py` 在无 DB 下覆盖等价契约，非新增问题。
- 总体判断：前轮 blocking finding 已真修，全套 E2E 与前后端单测均绿，全部 AC 打勾有真实测试支撑 → PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/e2e/smoke.spec.ts:202-237` 全套 E2E 通过，核对紧凑提示、分裂按钮、Escape 菜单与切信重新拦截；`src/frontend/src/components/MessageReader.test.tsx:663-701` 组件层一致。
- AC-0002：TICK-VALID，re_verified。`MessageReader.test.tsx:663-698` 验证箭头仅展开菜单、主按钮仅放行本封；`:1115-1130` 验证菜单内发件人放行 POST；E2E `smoke.spec.ts:206-213` 验证菜单与 Escape。
- AC-0003：TICK-VALID，re_verified。`MessageReader.test.tsx:680-684` 验证 Escape 与焦点恢复；全套 E2E 27/27 通过，覆盖键盘/鼠标交互与 `reader_toolbar.spec.ts`、`mail_body_viewport.spec.ts` 几何门禁。
- AC-0004：TICK-VALID，re_verified。前轮红灯已修：`browserTranslation.ts:54-65` 8s 有界超时 + `browserTranslation.test.ts:89-108` 挂起回退用例；`smoke.spec.ts:244-247` 注入禁用内建 AI 后 `/translate` 确定出站且 3/3 重跑通过；`MessageReader.test.tsx:1273-1285` 验证端侧成功不外发。
- AC-0005：TICK-VALID，re_verified。`MessageReader.test.tsx:1234-1255` 原位译文、语言标注、会话复用；`:1258-1271` 切走再切回不卡 loading；`:1392-1411` 切信晚到响应被丢弃。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/lib/mailTranslation.test.ts:27-51` 结构/链接保留与恶意转义；`MessageReader.test.tsx:1312-1329` srcdoc 保留图片目标且无 `<script>`；`tests/mail_core/test_translation_service.py:114-123` URL/验证码占位符。
- AC-0007：TICK-VALID，re_verified。`MessageReader.test.tsx:1352-1367` 502 失败重试、503 未配置就地说明；`:1369-1390` 切换译文保留图片授权与深浅色视图。
- AC-0008：TICK-VALID，re_verified。`browserTranslation.test.ts:39-57` 端侧不外发；`MessageReader.test.tsx:1312-1329` 负载不含原始 HTML/链接目标；`mailTranslation.test.ts:12-25` 隐藏/脚本内容不提取；`test_translation_service.py:150-164` 错误不含正文与凭据。
- AC-0009：TICK-VALID，trust_prior。`[deploy]` 项；自动证据已复验（`browserTranslation.test.ts` 分流/不外发/恶意译文 stub、`test_translation_service.py:182-231` 真实 socket 协议冒烟），但真实桌面浏览器 Translator API 与服务可用性依赖运行环境（可测试性声明列为操作者所有），无法独立复验。

coverage = 8/9

verdict: PASS
