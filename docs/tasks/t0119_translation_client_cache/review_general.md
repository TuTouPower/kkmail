# Task review t119（reviewer_focus: 通用）

- task：`t119_translation_client_cache`
- spec：`docs/tasks/t119_translation_client_cache/task.md`
- diff_anchor：`a756d565c5af798c77d871c3de08a6a0af513505`
- target：`git diff a756d565c5af798c77d871c3de08a6a0af513505`
- round：1
- reviewed_at：2026-12-06T02:46:23+08:00

reviewed_scope: d17d7ba5833ce895

## Findings

### t0119_gen_f0001 - bodyFingerprint 在每次渲染重算整封正文

- 严重度：minor
- 锚点：行为缺陷（性能）：大型 HTML 正文翻译期间每次进度更新重算 O(n) 指纹，造成主线程卡顿
- 位置：`src/frontend/src/components/MessageReader.tsx:94`
- 问题：`translationFingerprint` 在组件函数体顶层直接调用 `bodyFingerprint(detail.body, detail.body_type)`，未做 memo。翻译过程中 `translateSegments` 的进度回调经 `setTranslationStates` 触发高频重渲染，每次渲染都对整封正文重算 FNV-1a（多 MB HTML 正文时为 O(n)）。功能正确，但大正文翻译时存在可感知的主线程抖动风险。
- 建议：用 `useMemo` 以 `[selected?.id, detail?.body, detail?.body_type]` 缓存指纹，避免重渲染时重算。

### t0119_gen_f0002 - AC-0005 的 localStorage 读抛错分支缺测试

- 严重度：minor
- 锚点：AC-0005 覆盖不足（读抛错分支「可以再补一个 case」）
- 位置：`src/frontend/src/lib/translationCache.test.ts:77`
- 问题：现有用例只覆盖 `Storage.prototype.setItem` 抛错（77 行）与损坏 JSON（88 行），未覆盖 `getItem` 抛错（隐私模式/禁用存储）：AC-0005 明确写「读写抛错」。实现侧 `src/frontend/src/lib/translationCache.ts:16-17,28-37` 已有 try/catch 兜底并返回空 map，但无测试锁定该分支，属覆盖缺口而非实现缺失。
- 建议：增加 `vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('denied') })` 用例，断言 `readTranslationCache` 返回 null 且组件仍能完成翻译显示。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：不适用，本轮为首轮。
- 本轮新发现：2 条（均为 minor，非阻断）。
- 未进表的提示：`tests/mail_core/test_translation_api.py:154` 的 AC-0004 用例只比对单条 message detail 前后一致，未断言其它表/设置行不变；因本次 diff 无任何后端生产代码改动且 `src/mail_core/api/mail.py:217` 处理函数无 commit，AC-0004 仍成立，此点仅作加强证据的建议。`src/frontend/src/lib/translationCache.ts:71` 的 `removeTranslationCache` 仅测试引用、生产路径未使用，属可维护性提示，非缺陷。文件规模与复杂度均无异常。
- 总体判断：实现完整，6 条 AC 均有真实代码路径与测试支撑，无 critical/important；仅 2 条 minor（性能、测试覆盖），可 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/translationCache.ts:64` 按 messageId+fingerprint 写缓存；`src/frontend/src/components/MessageReader.tsx:188-197` 挂载时读取并置 done、`114` 行显示前校验指纹；`src/frontend/src/components/MessageReader.test.tsx:1287` 重挂载断言译文仍在且 translateCalls 未增加。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:289` 在 done 态用 showOriginal 切换；`src/frontend/src/components/MessageReader.test.tsx:1302-1306` 缓存命中后连续两次点击在原文/译文间切换且无新请求。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/lib/translationCache.ts:59-61` 指纹不符时删除条目并返回 null；`src/frontend/src/components/MessageReader.tsx:114,192-194` 拒绝展示并清理旧 done 态；`src/frontend/src/lib/translationCache.test.ts:37,44` 与 `src/frontend/src/components/MessageReader.test.tsx:1309` 覆盖内容变化与正文类型变化。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/api/mail.py:217` 翻译处理函数仅做消息存在性查询与设置读取、无 commit/无持久化，`src/mail_core/translation/service.py` 无 session；diff 无后端生产代码改动；`tests/mail_core/test_translation_api.py:154` 断言翻译前后详情一致（本地无 DB 环境未实跑，按处理函数代码与断言核验）。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/lib/translationCache.ts:16-17,28-40` 读写均 try/catch 静默降级；`src/frontend/src/components/MessageReader.test.tsx:1328` setItem 抛错后译文仍显示且无 `.reader-translation-error`；`src/frontend/src/lib/translationCache.test.ts:77` 断言写入失败不抛错、不落缓存。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/lib/translationCache.ts:50-52` 按 `TRANSLATION_CACHE_MAX_ENTRIES`/`TRANSLATION_CACHE_MAX_CHARS` 循环淘汰 `updatedAt` 最旧项；`src/frontend/src/lib/translationCache.test.ts:50,64` 分别覆盖条目数与总字符两维淘汰。

coverage = 6 / 6

verdict: PASS

## Round 2 (2026-12-06T02:51:41+08:00)

reviewed_scope: 6e0347c3c9175d3a

### 前轮 finding 复核

- t0119_gen_f0001（minor，性能）：已消除。`src/frontend/src/components/MessageReader.tsx:94` 已改为 `useMemo(() => (...), [selected?.id, detail])`，翻译进度回调触发的 `setTranslationStates` 重渲染不再重复调用 `bodyFingerprint` 哈希整封正文；`npx tsc -b` 与 `oxlint --deny-warnings` 通过。依赖项用整个 `detail` 略宽于 `[detail?.body, detail?.body_type]`（详情对象在无关字段变化时会多算一次），不影响正确性，可作为后续微调，不计 finding。
- t0119_gen_f0002（minor，测试覆盖）：已消除。`src/frontend/src/lib/translationCache.test.ts:88` 新增 `degrades silently when localStorage rejects reads (t119 AC-0005)`，mock `Storage.prototype.getItem` 抛错并断言 `readTranslationCache` 返回 null；`npx vitest run src/lib/translationCache.test.ts` 9 passed。

### 本轮新发现

- 本轮新发现：0 条。
- 范围外观察：组合运行 `src/lib/translationCache.test.ts` 与 `src/components/MessageReader.test.tsx` 时，既有用例 `does not crash and renders cleanly when non-mail queries are present in QueryCache` 偶发超时（waitFor 1000ms 边界；单文件单独运行连跑 3 次均通过）。该用例与 t119 行为路径无关（msg-catie 无正文指纹，hydration 直接返回），判定为既有测试时序不稳，不计入本 diff finding；若全量 `npm test` 复现，建议另开 follow-up（放宽该用例等待或消除 404 详情触发的瞬时 alert）。
- 其余 7 个视角（安全/正确性/契约·Breaking/性能·资源/架构·可维护性/健壮性·可观测/测试·文档·规格）本轮修复未引入新问题：`useMemo` 依赖无缺失、读抛错兜底不改变正常路径、后端仍无生产代码改动。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/translationCache.ts:64` 按 messageId+fingerprint 写缓存；`src/frontend/src/components/MessageReader.tsx:189-198` 挂载读取并置 done、`115` 行显示前校验指纹；`src/frontend/src/components/MessageReader.test.tsx:1287` 重挂载断言译文仍在且 translateCalls 未增加（本轮重跑通过）。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:290` 在 done 态用 showOriginal 切换；`src/frontend/src/components/MessageReader.test.tsx:1302-1306` 缓存命中后连续两次点击在原文/译文间切换且无新请求（本轮重跑通过）。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/lib/translationCache.ts:59-61` 指纹不符删除条目并返回 null；`src/frontend/src/components/MessageReader.tsx:115,193-195` 拒绝展示并清理旧 done 态；`src/frontend/src/lib/translationCache.test.ts:37,44` 与 `src/frontend/src/components/MessageReader.test.tsx:1309` 覆盖内容与正文类型变化（本轮重跑通过）。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/api/mail.py:217` 翻译处理函数仅做存在性查询与设置读取、无 commit/无持久化，`src/mail_core/translation/service.py` 无 session；本轮 diff 仍无后端生产代码改动；`tests/mail_core/test_translation_api.py:154` 断言翻译前后详情一致（本地无 DB 环境未实跑，按处理函数代码与断言核验）。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/lib/translationCache.ts:16-17,28-40` 读写均 try/catch 静默降级；`src/frontend/src/components/MessageReader.test.tsx:1328` setItem 抛错后译文仍显示且无 `.reader-translation-error`；`src/frontend/src/lib/translationCache.test.ts:77,88` 分别覆盖写抛错与读抛错（本轮新增用例通过）。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/lib/translationCache.ts:50-52` 按 `TRANSLATION_CACHE_MAX_ENTRIES`/`TRANSLATION_CACHE_MAX_CHARS` 循环淘汰 `updatedAt` 最旧项；`src/frontend/src/lib/translationCache.test.ts:50,64` 分别覆盖条目数与总字符两维淘汰（本轮重跑通过）。

coverage = 6 / 6

verdict: PASS
