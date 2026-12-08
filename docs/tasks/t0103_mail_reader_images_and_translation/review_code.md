# Task review t103（reviewer_focus: 代码）

- task：`t103_mail_reader_images_and_translation`
- spec：`docs/tasks/t103_mail_reader_images_and_translation/task.md`
- diff_anchor：`2efb3931a4cd259773381fc46f55fca41d950f3c`
- target：`git diff 2efb3931a4cd259773381fc46f55fca41d950f3c`
- round：1
- reviewed_at：2026-11-29T18:30:21+08:00

reviewed_scope: 7e1f8903d4c01276

## Findings

### t0103_code_f0001 - 切信再返回后翻译卡在「翻译中…」且按钮禁用，会话内无法重试

- 严重度：important
- 锚点：AC-0005；行为缺陷——输入：对邮件 A 点「翻译」后立刻切到 B 再切回 A；坏结果：A 永久停在 `loading`，按钮禁用，无法再次翻译
- 位置：`src/frontend/src/components/MessageReader.tsx:344-348`、`:589`、`:399`、`:438-440`
- 问题：切信 effect 递增 `translationGenerationRef` 并 abort controller，但不清空在途邮件的 `translationStates[msgId]`；abort 触发的 catch 因 `controller.signal.aborted` 直接 return（`:439`），不回写状态。返回 A 时 `currentTranslation.status` 仍为 `loading`，按钮渲染为「翻译中…」且 `disabled={translationStatus === 'loading'}`（`:589`），`handleTranslate` 又被 `:399` 的 loading 守卫挡住。结果与同文件 body sync 的做法不一致：后者在切信时 `setBodySync(null)`（`:342`），并用带 `generation` 字段的 `BodySyncState` 过滤，A→B→A 后状态干净。翻译状态缺少同样的复位机制，属于被破坏的功能。
- 建议：切信 effect 中把 `status === 'loading'` 的 translationStates 条目复位（删除或置 idle），或在 abort/失效分支的 catch 中清除该 messageId 的 loading 条目；与 body sync 采用同一套 `{message_id, generation}` 失效语义。

### t0103_code_f0002 - 首选的端侧翻译路径未做 URL/验证码占位保护，AC-0006 保留原值无实现支撑

- 严重度：important
- 锚点：AC-0006——要求「纯文本译文……URL 和验证码保留原值」
- 位置：`src/frontend/src/lib/browserTranslation.ts:107-112`；`src/frontend/src/components/MessageReader.tsx:437-442`；对照 `src/mail_core/translation/service.py:61-77`、`:149`、`:201-204`
- 问题：回退服务端路径用 `_protect_literals` 将 URL 与 4-12 位数字（验证码）替换为 `{{KKn}}`，响应后 `_restore_literals` 原值还原，确定性满足 AC-0006。但首选的浏览器端侧路径把原始 `segments` 逐条直接送入 `translator.translate()`（browserTranslation.ts:108-110），写回时也不做占位/还原。端侧模型不承诺原样保留验证码、URL 或地址元数据；浏览器支持端侧翻译的纯文本邮件会直接展示可能被改写的码值/链接，而同一邮件走回退路径则被保护。AC-0006 在端侧路径缺少实现，打勾不成立。
- 建议：抽取与服务端一致的本地占位/还原工具，在 `translateInBrowser` 调用前保护 URL/数字、收到译文后同序还原再写回；两条路径共用同一规则。

## 结论

- 前轮 finding 复核：无（Round 1）
- 本轮新发现：2 条（2 important）
- 未进表的提示：
    - 文件过大（按降级规则仅提示，不进表）：`src/frontend/src/components/MessageReader.tsx` 886 行（基线 690，本任务净增 196，≥800）；`src/frontend/src/design-system/components.css` 2025 行（+135）；`src/mail_core/api/mail.py` 1093 行（+46）；`src/frontend/src/components/MessageReader.test.tsx` 1398 行（+197，测试阈值 1200）。均由本任务继续堆大，未见不可拆的硬约束说明。
    - 圈复杂度：`handleTranslate`（`src/frontend/src/components/MessageReader.tsx:398-492`）手算约 CC 11，本任务新增，≥10 仅作结论提示，未进表。
    - 安全硬化（非 finding）：`src/mail_core/config/models.py:212-218` 未限制 `translation_endpoint` 的 scheme；若运维配置 http 端点，`src/mail_core/translation/service.py:162-166` 的 Bearer 凭据将明文过网。建议在部署文档约束或校验 https。
    - 边界副作用：`src/mail_core/translation/service.py:140` 对任何含 `<` / `>` 的片段一律 422；HTML 正文中转义的尖括号经 DOMParser 解码为 `<` 后在回退路径被拒，这类邮件无法经服务端翻译（`src/frontend/src/components/MessageReader.tsx:410-412`）。属安全策略的保守副作用，建议评估改为转义而非整条拒绝。
    - 性能：`src/frontend/src/lib/browserTranslation.ts:108-110` 逐条串行 `await translate()`，且端侧路径无条数/字符上限；长邮件数百文本节点时延明显，原文仍可读故不阻断。
    - 范围外观察：spec 与 blueprint 同步了 t103 契约与配置说明，未发现范围外功能或大面积无关改动。
- 总体判断：存在 2 条未解决 important（切信后翻译状态卡死、端侧路径缺 URL/验证码保护），且 AC-0006、AC-0009 打勾不成立，判 FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:760-775` 的 banner 条件 `!loadRemoteImages && preparedMailHtml && hasRemoteImages(...)` 配合 MR12「远程图片已拦截」、MR13「加载图片」主按钮与 `:763-768` 带 `title`/`aria-label` 的 `?` 状态提示；纯文本（`preparedMailHtml` 为空）、仅内联图片（`hasRemoteImages` 为 false）、已放行（`loadRemoteImages` 为 true）三态均不渲染该行。
- AC-0002：TICK-VALID，re_verified。`:770-803` 主按钮仅调 `handleAllowMessageImages`（`:215-240`），箭头 `openImageMenu`（`:208-213`）只展开菜单，菜单项才调 `handleAllowSenderImages`（`:242-263`），`canAllowSender` 为假时不渲染箭头；持久化/撤销沿用 t066 既有白名单，`src/frontend/src/components/SettingsModal.tsx:567` 文案同步至新菜单路径。
- AC-0003：TICK-VALID，re_verified。`:188-206` 的 Escape 捕获监听关闭菜单并把焦点恢复到箭头、外部 pointerdown 关闭；主按钮/菜单项均为原生 `<button>`，键盘与触屏可触发；`src/frontend/src/design-system/components.css` 的 `.remote-image-notice`/`.detail-sender-line` 用 `flex-wrap`，菜单 `position:absolute;right:0` 并带 `z-index`，深浅色引用语义 token。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:584-597` 的翻译入口位于发件人行（MR14）且与图片提示独立；`:399` 的 loading 守卫与按钮 `disabled` 去重；`:437-442` 先 `translateInBrowser` 再回退 `translateMessage`，端侧可用时不发服务端请求；loading 期间 `displayBody` 仍为原文（`:186`）。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:175`、`:183-186` 按 messageId 隔离译文与状态并缓存；`:610-611` 标注语言与引擎；`:344-346` 用 generation + abort + `isCurrent()`（`:405-406`）过滤晚到响应；切信时 `setShowOriginal(false)`。切信再返回的 loading 卡死另记于 f001。
- AC-0006：TICK-VOID，re_verified。`src/frontend/src/lib/mailTranslation.ts:54-63` 以 `textContent` 写回保留段落/表格/列表/图片/强调/链接结构，服务端路径也保护 URL 与验证码；但首选端侧路径（`src/frontend/src/lib/browserTranslation.ts:107-112`）未做占位保护，纯文本译文的 URL/验证码原值无实现支撑，AC 语义未被完整满足，见 f002。
- AC-0007：TICK-VALID，re_verified。`:471-485` 失败保留原文并置状态、`:594-595` 提供「重试」、`:617-619` 就地错误区；503 映射 `notConfigured` 并给出「浏览器不支持且未配置服务」说明；`:186` 的 `displayBody` 与 `loadRemoteImages`/`resolvedTheme` 相互独立，切视图/深浅色/放行图片不改变译文显示或图片授权。
- AC-0008：TICK-VALID，re_verified。仅在 `handleTranslate` 中发起（`:398`）；端侧在 top-level 调用（`browserTranslation.ts:50,84-117`）；回退只提交净化后的可见文字片段（`:410-412` + `mailTranslation.ts:25-47` 跳过 script/style/head/iframe/button 等与隐藏节点），`src/mail_core/translation/service.py:129-144` 校验纯文本/条数/字符上限，`:61-87` 占位保护；写回走 `textContent` 并再次经 `prepareMailHtml`/`buildMailSrcdoc`（`:373-396`）；服务端错误串固定（mail.py:649-655），不含正文或凭据。
- AC-0009：TICK-VOID，trust_prior。该 `[deploy]` AC 要求真实桌面浏览器 Translator API 与配置服务端点的合成邮件冒烟；`docs/tasks/t103_mail_reader_images_and_translation/progress.md` 未产出任何部署/浏览器冒烟证据，`tests/e2e/smoke.spec.ts` 新增用例基于 stub API 只覆盖回退分流，无法证明端侧真实可用。依赖的是实施侧打勾自述，证据不足。

coverage = 8 / 9

verdict: FAIL

## Round 2 (2026-11-29T18:41:57+08:00)

- task：`t103_mail_reader_images_and_translation`
- diff_anchor：`2efb3931a4cd259773381fc46f55fca41d950f3c`
- target：`git diff 2efb3931a4cd259773381fc46f55fca41d950f3c`
- round：2

reviewed_scope: de7a988339206964

### 前轮 finding 复核（以 diff / 当前代码为准，不采信处置表自称）

- t0103_code_f0001（important）—— 已消除。`src/frontend/src/components/MessageReader.tsx:335-355` 的切信 effect 在 `:344-346` 递增 `translationGenerationRef` 并 abort/清空 controller 后，新增 `:350-352` `setTranslationStates(prev => Object.fromEntries(Object.entries(prev).filter(([, s]) => s.status !== 'loading')))`，只丢弃在途 loading 条目、保留 done/error 作为会话缓存；`:475` 的 catch 用 `controller.signal.aborted || !isCurrent()` 拦截 abort 后的迟到写回。A→B→A 再进入 A 时 `translationStates[A]` 已不存在，`translationStatus`（`:184`）回到 `idle`，按钮渲染为「翻译」且未被 `disabled`（`:591-603`），可重新触发。缺陷根因（未清 loading + abort 不回写）两根均已堵住。
- t0103_code_f0002（important）—— 已消除。新增 `src/frontend/src/lib/mailTranslation.ts:65-99` 的 `LITERAL_PATTERN` / `protectLiterals` / `restoreLiterals`，与服务端 `src/mail_core/translation/service.py:25` 的 `_LITERAL_RE` 及 `:61-87` 的 `_protect_literals` / `_restore_literals` 同规则；`src/frontend/src/lib/browserTranslation.ts:13` 导入该工具，`:121` 翻译前保护 URL 与 4-12 位数字，`:127` 译文写回前同序还原。首选端侧路径现与回退路径同样保留 URL/验证码原值，AC-0006 在端侧路径有实现支撑。
- t0103_test_f0001（test reviewer 提出，代码侧相关生产超时）—— 生产侧已修。`src/frontend/src/lib/browserTranslation.ts:54-65` 新增 `withTimeout`（`STEP_TIMEOUT_MS = 8000`），在 `:105` 语言检测、`:108-111` availability、`:116-119` create、`:124` 逐条 translate 全部加界；任一超时或异常经 `:128-129` catch 返回 `null`，由 `MessageReader.tsx:453-459` 回退服务端。测试层 verdict 属 test reviewer 职责，本轮仅核实生产侧修复存在。

### 本轮新发现

0 条。三处修复（loading 复位、共享占位保护、端侧有界超时）均未引入新的阻断缺陷。

### 未进表的提示（非阻断）

- 文件过大（降级规则，仅提示）：`src/frontend/src/components/MessageReader.tsx` 892 行、`src/frontend/src/components/MessageReader.test.tsx` 1413 行（测试阈值 1200）、`src/frontend/src/design-system/components.css` 2025 行、`src/mail_core/api/mail.py` 1093 行；均由本任务继续堆大，未见不可拆硬约束说明。
- 圈复杂度：`handleTranslate`（`src/frontend/src/components/MessageReader.tsx:404-492`）手算约 CC 11，本任务新增，≥10 仅作提示，未进表。
- 轻微边缘副作用（沿用服务端既有设计，非新增阻断）：`mailTranslation.ts:97` 的 `restoreLiterals` 对每段 `.trim()`，行内文本节点的尾随空格可能被清理；服务端 `_restore_literals` 同样 strip，属保守清理。
- 安全硬化（Round 1 提示，仍未闭环，非阻断）：`src/mail_core/config/models.py` 未限制 `translation_endpoint` scheme，若配置 http 端点则 `service.py` 的 Bearer 凭据明文过网；建议在部署文档约束或校验 https。
- AC-0009 真实桌面浏览器端侧冒烟仍为 operator-owned，`[deploy]` 结果未以脱敏文件落库；按批准的可测试性声明归为 trust_prior，见下。

### 总体判断

前轮 3 条 finding 均经 diff / 当前代码确认真修，未发现修复引入的新 blocker；AC-0001~AC-0008 打勾在代码层复验成立，AC-0009 为 `[deploy]` 且实现层双路径完整、真实浏览器可用性按批准的可测试性声明为操作者所有（trust_prior）。本轮 PASS。

### 系统性 follow-up

无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:766-815` 以 `!loadRemoteImages && preparedMailHtml && hasRemoteImages(sanitizedHtml)` 为 banner 条件，`:768`「远程图片已拦截」、`:776-781`「加载图片」主按钮、`:771-774` 带 `title`/`aria-label` 的 `?` 防追踪说明；纯文本（`preparedMailHtml` 为空）、仅内联图片（`hasRemoteImages` 为 false）、已放行（`loadRemoteImages` 为 true）均不渲染。
- AC-0002：TICK-VALID，re_verified。`:776-805` 主按钮仅调 `handleAllowMessageImages`（`:215-240`），箭头 `openImageMenu`（`:208-213`）只展开菜单，菜单项才调 `handleAllowSenderImages`（`:242-263`）；`canAllowSender` 为假时不渲染箭头；放行持久化/撤销沿用 t066 既有白名单。
- AC-0003：TICK-VALID，re_verified。`:188-206` 的 Escape 捕获监听关闭菜单并把焦点恢复到箭头、外部 pointerdown 关闭；主按钮/菜单项均为原生 `<button>`，键盘/触屏可触发；`src/frontend/src/design-system/components.css` 的 `.remote-image-notice`/`.detail-sender-line` 用 `flex-wrap`、菜单 `position:absolute` 并带 `z-index`、深浅色引用语义 token。
- AC-0004：TICK-VALID，re_verified。`:589-603` 翻译入口位于发件人行（MR14）且与图片提示独立；`:405` loading 守卫 + `:595` `disabled` + `:444` 生效后 `isCurrent` 去重，重复点击不会提交第二个请求；`:443` 先调 `translateInBrowser`，端侧可用时不发服务端请求，`:453-459` 才回退。
- AC-0005：TICK-VALID，re_verified。`:175-186` 按 messageId 存译文与状态并缓存；本轮 f001 修复 `:350-352` 切信清除在途 loading，`:344-346`、`:404-412`、`:444`、`:455`、`:475` 以 generation + abort + `isCurrent()` 过滤晚到响应；`:353` 切信 `setShowOriginal(false)`，切换邮件不串状态。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/lib/mailTranslation.ts:54-63` 以 `textContent` 写回保留段落/表格/列表/图片/链接/强调结构；本轮 f002 修复后 `:65-99` 的 `protectLiterals`/`restoreLiterals` 被端侧路径（`browserTranslation.ts:121,127`）采用，与服务端 `service.py:25,61-87` 同规则，URL 与验证码两路均保留原值。
- AC-0007：TICK-VALID，re_verified。`:474-490` 失败保留原文并置 error 状态、`:600-602` 提供「重试」、`:623-625` 就地错误区；503 映射 `notConfigured` 并在 `:485-488` 给出「浏览器不支持且未配置服务」说明；`displayBody`（`:186`）与 `loadRemoteImages`/`resolvedTheme` 独立，切视图/深浅色/放行图片不改变译文视图或图片授权。
- AC-0008：TICK-VALID，re_verified。仅 `handleTranslate`（`:404`）触发；端侧在 top-level 调用且不外发（`browserTranslation.ts:52,98-132`）；回退仅提交净化后可见文字片段（`mailTranslation.ts:11-47` 跳过 script/style/head/iframe/button 及隐藏节点；`service.py:129-144` 校验纯文本/条数/字符上限）；写回走 `textContent` 并再经 `prepareMailHtml`/`buildMailSrcdoc`（`:378-402`）；服务端错误串固定，`mail.py` 不含正文或凭据。
- AC-0009：TICK-VALID，trust_prior。`[deploy]` 项；实现层双路径完整（`browserTranslation.ts` 端侧 + `service.py` 回退），交付内含 `tests/mail_core/test_translation_service.py:182-231` 真实 socket 协议级冒烟与 `.scratch/translation_spike_result.json` 六项 PASS；真实桌面浏览器 Translator API 与在线服务可用性按已批准的可测试性声明为操作者所有，无法独立复验。

coverage = 8 / 9

verdict: PASS
