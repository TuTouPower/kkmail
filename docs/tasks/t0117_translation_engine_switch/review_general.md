# Task review t117（reviewer_focus: 通用）

- task：`t117_translation_engine_switch`
- spec：`docs/tasks/t117_translation_engine_switch/task.md`
- diff_anchor：`6af8e2dcaddc209c70ced3398b90da99ce6007e0`
- target：`git diff 6af8e2dcaddc209c70ced3398b90da99ce6007e0`
- round：1
- reviewed_at：2026-12-06T00:23:35+08:00

reviewed_scope: f135822ec1ee6c0f

## Findings

### t0117_gen_f0001 - 引擎偏好未等设置加载完成即参与分流，设置读取中/失败时静默退化为 auto

- 严重度：important
- 锚点：AC-0003（`server` 时点击翻译不得调用浏览器 `Translator`）、AC-0004（`browser` 时不得提交服务端翻译请求）
- 位置：`src/frontend/src/components/MessageReader.tsx:77-79`、`src/frontend/src/components/MessageReader.tsx:197-215`、`src/frontend/src/components/MessageReader.tsx:251`；`src/frontend/src/lib/translationProvider.ts:80-84`
- 问题：阅读器用 `settingsQuery.data?.settings?.translation_engine` 推导引擎，但在 `settingsQuery` 仍处于 loading、或 `/api/settings` 读取失败时该值为 `undefined`，`translationEngine` 直接落到 `'auto'`；`handleTranslate` 只检查 `detail`/`body`（按钮可用性同样未等待 settings），不检查 `settingsQuery.isSuccess`。可复现场景一：已保存 `server`，设置请求慢（或返回错误），用户点「翻译」，`translateSegments` 走 `auto` 分支先调用 `translateInBrowser`，违反 AC-0003，并可能重新触发本 task 要规避的语言包下载长等待。场景二：已保存 `browser`（正文不出设备的显式选择），设置请求失败且浏览器不可用，`auto` 会回退提交服务端翻译，正文被发送到外部服务，违反 AC-0004 与 spec「`browser` 只用端侧，不提交服务端请求」。设置查询失败也没有任可见提示或日志。
- 建议：翻译动作前确保 `settingsQuery` 已成功返回（按钮在 `settingsQuery.isPending` 时禁用，或 `handleTranslate` 内等待/校验）；`settingsQuery.isError` 时显示明确错误并拒绝翻译，不要静默按 `auto` 处理；必要时补诊断日志。

### t0117_gen_f0002 - `server` 引擎未配置时复用含浏览器建议的旧文案

- 严重度：minor
- 锚点：AC-0003（服务端未配置时显示明确的未配置提示）
- 位置：`src/frontend/src/lib/translationProvider.ts:16`（`NOT_CONFIGURED_MESSAGE`）
- 问题：`enginePreference === 'server'` 且服务端未配置时，抛出的仍是 `auto` 场景文案「浏览器翻译不可用，且未配置服务端翻译……也可……检查浏览器是否支持内置翻译」。文案虽包含「未配置服务端翻译」，但以浏览器不可用开头并引导检查浏览器，与用户已显式选择的 `server` 引擎语义冲突，容易误判。
- 建议：按 `enginePreference` 生成未配置文案；`server` 明确提示配置服务端翻译，`browser` 使用独立的浏览器错误文案。

### t0117_gen_f0003 - 长期 spec 仍保留「端侧失败一律回退服务端」的无条件表述

- 严重度：minor
- 锚点：文档/配置一致性；与 AC-0004「`browser` 不提交服务端请求」冲突
- 位置：`docs/specs/inbox_ui_and_search.md:24`（正文翻译路径契约段）
- 问题：本段首句已改为按 `translation_engine` 分流并声明 `browser` 不提交服务端，但同段随后仍写「浏览器不支持、语言对不可用或端侧失败时回退到部署显式配置的服务端点」。该句只对 `auto` 成立，对 `browser` 不成立，长期规范自相矛盾，后续实现容易被误导。
- 建议：把该回退句限定为 `auto` 路径，或拆成 `auto` / `browser` 两种语义分别描述。

### t0117_gen_f0004 - AC-0002/AC-0004 的测试只覆盖部分子句

- 严重度：minor
- 锚点：AC-0002（打开显示已保存值、保存后回显新值）、AC-0004（`browser` 引擎成功时只走浏览器、不发服务端）
- 位置：`src/frontend/src/components/SettingsModal.test.tsx:216-231`；`src/frontend/src/lib/translationProvider.test.ts:92-100`
- 问题：AC-0002 的用例只设置无 `translation_engine` 的响应，验证默认显示「自动」与仅提交 `translation_engine` 字段；没有用非默认已保存值验证「打开时显示已保存值」，也没有断言「保存后回显新值」（测试桩 PUT 不持久化，GET 仍返回旧 settings，若断言回显会失败）。AC-0004 只测「浏览器不可用 → 报错且不发服务端」分支，未测 `browser` 引擎下 `Translator` 可用时只调用浏览器、不提交服务端请求的成功路径（该路径目前仅由 auto 用例间接覆盖）。属覆盖可更广，不阻断。
- 建议：补 saved engine 非默认值的打开/保存回显用例，以及 browser 引擎成功路径的调用次数断言；同时可补 server 引擎 + 服务端未配置的提示用例。

## 结论

- 本轮新发现：4 条
- 未进表的提示：无文件过大或复杂度异常；未单独重跑 `npm run build`、模板契约与敏感文档扫描，但本 diff 未触及这些产物面。
- 总体判断：主流程实现与测试基本完整，但 `server`/`browser` 引擎在设置未就绪或读取失败时会静默退化为 `auto`，存在违反 AC-0003/AC-0004 的可观测行为（含 browser-only 场景下正文可能被发送到服务端），未解决前不可放行。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。独立运行 DB 用例 `test_settings_api_persists_translation_engine` 与 `tests/mail_core/test_settings_store.py`：GET 默认 `auto`，PUT `server` 回显 `server`，非法值 400 且旧值保持；`PUBLIC_SETTING_KEYS` 已含 `translation_engine`。
- AC-0002：TICK-VALID，re_verified。`SettingsModal.test.tsx` 实跑通过：ST17 卡片渲染「翻译引擎」选择、默认显示自动、仅提交变化的 `translation_engine` 字段；保存后 `setQueryData` + invalidate 回显由代码核验。非默认已保存值与回显断言缺口见 f004。
- AC-0003：TICK-VOID，re_verified。`MessageReader.test.tsx` 的 server-only 用例与 `translationProvider.test.ts` 证明主路径不调用浏览器；但 f001 的设置加载竞态会使 server 偏好退化为 auto 并调用 `Translator`，AC 的绝对约束未成立。
- AC-0004：TICK-VOID，re_verified。`fails without a server request when the browser-only engine is unavailable` 证明不可用分支不发服务端请求；但 f001 的 settings 读取失败 + 浏览器不可用场景会回退服务端，违反「不提交服务端翻译请求」。
- AC-0005：TICK-VALID，re_verified。auto 的浏览器优先、失败回退、503 未配置既有用例全部通过（前端 60 files / 680 tests），代码分支对 auto 保持原顺序，未改动语言包下载流程。

coverage = 3 / 5

verdict: FAIL

## Round 2 (2026-12-06T00:36:11+08:00)

reviewed_scope: b811eea2cf05640a

### 前轮 finding 复核

- `t0117_gen_f0001`（important）：已消除。`MessageReader.tsx:77-80` 以 `settingsQuery.isSuccess` 构造 `settingsReady`，未就绪时 `translationEngine` 为 `null`；`:200-202` 在 `handleTranslate` 中拒绝翻译并按错误态提示、触发 `refetch`；`:258-271` 在设置 pending 时禁用按钮并显示「翻译设置加载中」，失败时显示「翻译设置加载失败，点击重试」。新增 `MessageReader.test.tsx` 的「disables translation until the engine preference has loaded」与「refuses translation with an explicit error when the engine preference fails to load」实跑通过，不再存在 server/browser 偏好静默退化为 auto 的路径。
- `t0117_gen_f0002`（minor）：已消除。`translationProvider.ts:8` 新增 `SERVER_NOT_CONFIGURED_MESSAGE`；`:72-74` 的 `classifyServerFailure(..., enginePreference)` 在 `server` 引擎 503 时返回服务端专用文案；新增 `translationProvider.test.ts` 的「reports a server-specific message when server-only is not configured」通过。
- `t0117_gen_f0003`（minor）：已消除。`docs/specs/inbox_ui_and_search.md:24` 已改为「端侧不可用或失败时的路由完全由引擎偏好决定，只有 `auto` 才回退……」，并明确 `browser` 下直接报错，旧的无条件回退表述已删除。
- `t0117_gen_f0004`（minor）：已消除。新增 `SettingsModal.test.tsx` 的已保存非默认值显示/保存后回显用例（PUT stub 同步写回 `settingsResponse`，回显断言真实）、`translationProvider.test.ts` 的 `browser` 成功路径与 server 未配置提示用例，以及上述 MessageReader 设置门控用例；本轮实跑 3 个测试文件 121 passed、全量前端 685 passed。

### 本轮新发现

0 条。修复引入的 `translationEngine | null` 门控、设置失败重取路径与 server 专用文案均未发现新的阻塞或非阻塞缺陷。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑 DB 用例 `test_settings_api_persists_translation_engine` 与 `test_settings_store.py`：GET 缺省 `auto`、PUT `server` 回显、非法值 400 且旧值保持；本轮 3 passed。
- AC-0002：TICK-VALID，re_verified。`SettingsModal.test.tsx` 新增已保存非默认 `server` 打开显示、改为 `browser` 保存回显与仅提交变化字段的用例，121 passed；全量前端 60 files / 685 passed。
- AC-0003：TICK-VALID，re_verified。`MessageReader.test.tsx` 的 server-only 用例、设置 pending 禁用/失败拒绝用例与 `translationProvider.test.ts` 的 server 未配置文案用例均通过；设置未成功前不会进入 auto 分流。
- AC-0004：TICK-VALID，re_verified。`translationProvider.test.ts` 新增 browser 成功不请求服务端用例，并保留 browser 不可用不请求服务端用例；设置失败时 reader 直接报错而非回退服务端。
- AC-0005：TICK-VALID，re_verified。auto 的浏览器优先、失败回退、503 未配置既有用例全部通过；代码对 auto 分支保持原顺序，未改语言包下载流程。

coverage = 5 / 5

### 本轮结论

- 前轮 1 important + 3 minor 均已按 diff 与实跑结果核实修复，未采信 progress.md 自述。
- 未进表的提示：本轮全量前端首跑出现 1 例既有计时型 flaky（`settings_account_form.countdown.test.tsx`），隔离与二次全量均通过，与本次 diff 无关；后端相关 settings/translation 用例 3 passed，E2E 全量 32 passed。
- 系统性 follow-up：无

verdict: PASS
