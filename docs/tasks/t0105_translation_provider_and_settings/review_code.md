# Task review t105（reviewer_focus: 代码）

- task：`t105_translation_provider_and_settings`
- spec：`docs/tasks/t105_translation_provider_and_settings/task.md`
- diff_anchor：`50ece14af584ef42d6e361d80149cdb223d8545b`
- target：`git diff 50ece14af584ef42d6e361d80149cdb223d8545b`
- round：1
- reviewed_at：2026-11-30T05:25:55+08:00

reviewed_scope: 2d71a9ffc7aa2394

## Findings

### t0105_code_f0001 - ST17「目标语言」字段超出范围且半接线，改值后标签与译文不一致

- 严重度：minor
- 锚点：行为缺陷 + 规格「不偏航 / 不自由发挥」；spec 范围只要求端点、模型、凭据引用，非范围明确排除目标语言选择器；blueprint 第十六节第 1 条列举的运行时设置也不含目标语言。
- 位置：`src/frontend/src/components/SettingsModal.tsx:661`、`src/mail_core/translation/service.py:30`、`src/frontend/src/components/MessageReader.tsx:583`
- 问题：ST17 暴露可编辑的「目标语言」输入。后端 `_SYSTEM_PROMPT` 固定要求译为简体中文，`TranslationResult.target_lang` 却直接返回该配置值；用户改成 `ja` 保存后，MR15 显示「译文 · ja」，正文仍是简体中文。默认 `zh-CN` 时无症状，属半接线而非 AC 缺失。
- 建议：从 ST17 移除该字段（保持 t103 固定简体中文），或让 `_SYSTEM_PROMPT` 按 `translation_target_lang` 生成并同步更新 blueprint 契约；两者取一，避免可改但不生效的配置面。

## 结论

- 前轮 finding 复核：Round 1，无。
- 本轮新发现：1 条（minor）。
- 未进表的提示：
    - 文件过大：`src/frontend/src/components/MessageReader.tsx` 852 行（本 task 净减 7 行）、`src/frontend/src/components/SettingsModal.tsx` 691 行（净增 43 行），按量化标准仅作提示；后者为单页多卡片设置面板，拆分需引入新路由/组件，非本 task 硬约束缺失。
    - 重复：`src/mail_core/accounts/settings_store.py:14` 的 `PUBLIC_SETTING_KEYS` 与 `:84` 的 `TRANSLATION_SETTING_KEYS` 翻译键完全重复；新增翻译键时漏改其一会导致「可存但不可生效」。当前两集合一致，未产出可观测分叉，仅提示。
    - 进度比例：`src/frontend/src/components/MessageReader.tsx:419` 在 `progress.total` 为 null 时退化为 `loaded`（字节数）并被夹到 1，可能提前显示 100%；Chrome downloadprogress 实际提供 total，该分支近乎不可达，非 finding。
    - 复杂度：未发现函数达 McCabe ≥10，无。
    - 范围外观察：无。
- 总体判断：核心交付（downloadable/downloading 触发 create 与进度、统一 TranslationProvider、503 分类、设置白名单/校验/DB 覆盖、凭据引用不入库不落日志、按钮迁移与可访问状态、谎报文案清除）实现层完整；仅 1 条 minor，未解决 critical / important 为 0。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.ts:125-141` 仅 `unavailable` 提前返回 null，`downloadable`/`downloading` 均以 `monitor` 调 `create()`；`src/frontend/src/components/MessageReader.tsx:405-443` 端侧成功后只用 `translateSegments` 返回值，不再调 `translateMessage`；`src/frontend/src/lib/translationProvider.test.ts:45-52` 断言浏览器成功时 fetch 零调用。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.ts:140` 对非 `available` 用 `DOWNLOAD_TIMEOUT_MS=300_000`，`:127-131` 注册 `downloadprogress` 上报；`src/frontend/src/lib/browserTranslation.test.ts:79-87` 对 `downloading` 断言 create+translate 各 1 次且非 null。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/lib/translationProvider.ts:29-39` 浏览器 null 时回退 `translateMessage` 并把 503 分类为 `TranslationNotConfiguredError`；`src/frontend/src/components/MessageReader.tsx:456` 文案含「设置 → 通用 → 翻译服务」与「支持的浏览器」指引；全仓已无「当前浏览器不支持端侧翻译」谎报（grep 0 命中）。可操作指引断言不足属测试轴 finding（见 review_test.md t0105_test_f0001），不否定实现层成立。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/accounts/settings_store.py:14-26` 白名单 7 键、`:122-143` 校验 enabled/max_chars/timeout；`translation_credential_ref` 不含 secret 前缀但只存指针名，密钥经 `src/mail_core/translation/service.py:144-154` 由 `CredentialStore` 从 env 解析，无入库/回显/日志；`src/mail_core/api/mail.py:649-651` 每次请求读 DB 覆盖，`service.py:90-114` 层叠生效，单测 `test_translation_config_from_settings_overrides_env` 覆盖。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:519-539` MR14 位于工具栏 `reader-toolbar-actions` 且在 MR11（`:540`）之前，`className="reader-action"` 与已读/未读同源，`src/frontend/src/design-system/components.css:1375-1384` 为 36×36。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:532-537` 提供 `title`（含进度百分比/翻译中/重试翻译/看原文）、`aria-label`、`disabled`、`aria-pressed`；`:377` 与 `:533` 双守卫阻止 loading 期二次提交；loading 时 `displayBody` 仍为原文（`:185-186`）。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:316-324` 切信递增 generation、abort 旧请求并清除 loading 态；`:383-384,427,445` 以 `isCurrent()` 丢弃晚到响应；`:431-435` 保持原文/译文写回路径与 iframe/CSP；译文切换不改图片授权状态（`:588-590` 之外无相关写入）。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.test.tsx:16-29` stub 由 `'available'` 改为 `'downloadable'`；`src/frontend/src/lib/browserTranslation.test.ts:74-96` 新增 downloadable/downloading 触发 create 与进度上报断言，旧守门 `availability !== 'available'` 下这些断言必失败；`src/frontend/src/lib/translationProvider.test.ts:45-52` 的 `'available'` 仅用于路由成功态，不替代下载路径。
- AC-0009：TICK-VALID，trust_prior。`[deploy]` 依赖真实桌面浏览器语言包下载与在线服务端点；实现层（上述 AC-0001/002/004 代码）、自动证据（前端 97 项单测、lint/tsc/css:check、E2E `[data-ui=MR14]` 分流、后端配置覆盖单测）完整，`progress.md` 明确 operator-owned 且按 t103 先例声明未产出真实冒烟脱敏文件，依 t103 先例采信。

coverage = 8/9

verdict: PASS

## Round 2 (2026-11-30T05:30:48+08:00)

reviewed_scope: 9302283195b68be6

### 前轮 finding 复核

- t0105_code_f0001（minor）：已消除。ST17 三处均已无 `translation_target_lang`——派生 state `src/frontend/src/components/SettingsModal.tsx:127-133` 仅含 enabled/endpoint/model/credentialRef/maxChars/timeoutS；提交字段数组 `:637-642` 无目标语言；JSX 输入 `:655-660` 无目标语言输入框。后端 `src/mail_core/translation/service.py:28-36` 的 `_SYSTEM_PROMPT` 仍固定「Translate every item to Simplified Chinese (zh-CN)」，实际译文固定简体中文。f001 所述「改成 ja 后 MR15 显示 ja、正文仍中文」已无 UI 入口可触发。按 f001 建议选项 1（移除字段、后端保持简体中文）落地，复核通过。

### Findings

Round 2 零 finding。

### 结论

- 前轮 finding 复核：t0105_code_f0001 已消除（以完整 diff 为准，不采信处置表自述）。
- 本轮新发现：0 条。
- 未进表的提示：
    - f001 修复残留：`translation_target_lang` 仍在 app settings 白名单（`src/mail_core/accounts/settings_store.py:22,90`）且 `translation_config_from_settings`（`src/mail_core/translation/service.py:101-105`）仍会层叠该键；但 ST17 不暴露、默认 `zh-CN`、服务端 system 提示固定简体中文，无用户可见的行为分叉，仅作残留提示，不进 finding 表。
    - 前轮已提示项（文件过大、重复键集合、进度比例退化分支、复杂度）本轮无变化，不再重复。
- 总体判断：核心交付（downloadable/downloading 触发 create 与进度、统一 TranslationProvider 与 503 分类、设置白名单/校验/DB 覆盖、凭据指针不入库不落日志、按钮迁移工具栏与可访问状态、谎报文案清除）实现层完整；前轮唯一 minor 已修，未解决 critical / important 为 0。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.ts:122-141` 仅 `unavailable` 提前返回 null，`downloadable`/`downloading` 均以 monitor 调 `create()`；`src/frontend/src/components/MessageReader.tsx:413-429` 端侧成功即返回，不再调服务端；`src/frontend/src/lib/translationProvider.ts:30-32` 浏览器命中时零 fetch。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.ts:139-142` 非 available 用 `DOWNLOAD_TIMEOUT_MS=300_000`，`:127-131` 注册 `downloadprogress` 上报；`src/frontend/src/components/MessageReader.tsx:417-425` 进度回调刷新按钮百分比 title。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/lib/translationProvider.ts:34-39` 浏览器 null 调 `translateMessage`，503 归 `TranslationNotConfiguredError`；`src/frontend/src/components/MessageReader.tsx:456` 文案指向「设置 → 通用 → 翻译服务」及支持的浏览器；全仓生产代码无「当前浏览器不支持端侧翻译」（仅 task/pending 叙述历史命中）。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/SettingsModal.tsx:127-133,631-660` ST17 提供端点/模型/凭据引用/上限/超时（目标语言已移除）；`src/mail_core/accounts/settings_store.py:15-30,119-141` 白名单与校验；`src/mail_core/translation/service.py:90-114` 覆盖层叠；`src/mail_core/api/mail.py:649-652` 每次请求读 DB 覆盖；`settings_store.py:33-46` 凭据引用不含 secret 前缀、只存指针，密钥由 CredentialStore 从 env 解析，无入库/回显/日志。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:519-539` MR14 位于 `reader-toolbar-actions` 且在 MR11 之前，`className="reader-action"` 与已读/未读同源；36×36 样式未变；`src/frontend/src/lib/uiReference.ts:67` 标注「工具栏翻译入口」。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:520-538` title（下载%/翻译中/看原文/重试）、aria-label、disabled、aria-pressed 齐全；`:377` loading 守卫 + `:418,427` isCurrent 双重检查 + 按钮 disabled 阻止二次提交；`:184-185` loading 期 `showingTranslation=false`，`displayBody` 仍为原文。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:379-384` 切信递增 generation 并 abort 旧请求，`:418,427,445` isCurrent 丢弃晚到响应；`:431-443` 原文/译文写回与 iframe/CSP 路径未变；译文切换不触及图片授权状态。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/lib/browserTranslation.test.ts` 改 stub 为 `downloadable`/`downloading` 并断言 create+进度，`src/frontend/src/components/MessageReader.test.tsx` 用 `[data-ui=MR14]`，`src/frontend/src/lib/translationProvider.test.ts` 断言浏览器命中 fetch 零调用；旧守门 `availability !== 'available'` 下新用例必失败。本轮 ST17 新增 PUT 断言 `src/frontend/src/components/SettingsModal.test.tsx:180-196`。
- AC-0009：TICK-VALID，trust_prior。`[deploy]` 真实桌面浏览器语言包下载与在线服务端点为 operator-owned；实现层（AC-0001/002/004）与自动证据（前端单测/tsc/lint/build、E2E `[data-ui=MR14]` 分流、后端配置覆盖单测，见 `docs/tasks/t105_translation_provider_and_settings/progress.md:55-56`）完整，按 t103 先例采信。

coverage = 8/9

verdict: PASS
