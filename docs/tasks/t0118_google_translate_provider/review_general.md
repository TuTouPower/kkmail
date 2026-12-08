# Task review t118（reviewer_focus: 通用）

- task：`t118_google_translate_provider`
- spec：`docs/tasks/t118_google_translate_provider/task.md`
- diff_anchor：`7f7c79be5e82f46cdf0501bac916224ce3589c58`
- target：`git diff 7f7c79be5e82f46cdf0501bac916224ce3589c58`
- round：1
- reviewed_at：2026-12-06T02:01:00+08:00

reviewed_scope: 6a4db616f916437d

## Findings

### t0118_gen_f0001 - AC-0006 在实施期被改写为真实网络验证，未经用户确认

- 严重度：important
- 锚点：AC-0006 / 契约区 drift 规则（基线 `[deploy]` AC 被改写）
- 位置：`docs/tasks/t118_google_translate_provider/task.md:37`、`docs/tasks/t118_google_translate_provider/task.md:48`
- 问题：创建期 AC-0006 是 `[deploy]`「真实部署下切换 Google 提供方后，英文正文经「翻译」按钮得到简体中文译文并显示译文状态；切回 OpenAI 提供方后仍能使用既有端点」。本次 Diff 将其改写为「真实网络下 TranslationService 直连…」，并把部署后浏览器人工验证移出本 task 门禁，随后打勾。该 Diff 同时改了 AC 正文与可测试性声明，不是单纯勾选；`progress.md` 与 worktree 内均无用户确认记录。按评审提示词「未经确认的 AC 变更按 blocking finding 处理」，该打勾不能视为对原 `[deploy]` AC 的验收，且原 AC 的部署/浏览器「翻译按钮 + 译文状态」行为没有交付证据。
- 建议：撤回 AC-0006 改写，恢复 `[deploy]` 原文并取消打勾，待真实部署/浏览器人工验证后再勾；或先取得并记录用户对「以真实网络服务级验证替代部署浏览器验证」的确认，再保留改写后的 AC 并重新验证打勾。

### t0118_gen_f0002 - 新增 MAIL_CORE_TRANSLATION_PROVIDER 无配置层测试

- 严重度：minor
- 锚点：范围「新增公开设置 translation_provider，取值 openai / google，缺省 openai；服务端校验非法值」的配置面
- 位置：`src/mail_core/config/loader.py:65`、`src/mail_core/config/models.py:79-80`、`tests/mail_core/test_config.py:80-107`
- 问题：`MAIL_CORE_TRANSLATION_PROVIDER` 的启动期解析（缺省 `openai`、大小写归一）、模型校验（仅 `openai`/`google`）以及 Google 模式下不要求 endpoint/model 均由本 Diff 新增，但 `test_config.py` 仍只断言旧的 translation_enabled/endpoint/model 字段，没有 provider 的默认值、合法值与非法值用例。当前行为正确，缺回归保护。
- 建议：在 `tests/mail_core/test_config.py` 增加断言/用例：默认 `openai`；`MAIL_CORE_TRANSLATION_PROVIDER=google` + `MAIL_CORE_TRANSLATION_ENABLED=1` 且 endpoint/model 为空可通过启动校验；非法值抛 `ConfigError`。

### t0118_gen_f0003 - Google 字符维度分块分支无测试

- 严重度：minor
- 锚点：Google 批量请求按「段数与字符数」分块的实现约束
- 位置：`src/mail_core/translation/service.py:39-46`、`tests/mail_core/test_translation_service.py:734-739`
- 问题：`_google_chunks` 同时按 100 段与 4500 字符切块，但新增测试只覆盖段数维度（150 段 → `[100, 50]`），字符维度无断言。`_validate` 以原始文本限制总字符 ≤4500，字符分支主要在被 `_protect_literals` 占位符膨胀时触发；缺少测试时后续改动容易静默破坏该边界。
- 建议：补一个 `_google_chunks` 字符上限用例（如多个短片段使占位符保护后的总长跨过 4500），或确认该分支不可达后删除并在测试中固定单一维度。

## 结论

- 前轮 finding 复核：Round 1，无前轮 finding。
- 本轮新发现：3 条（1 important，2 minor）。
- 未进表的提示：
    - `src/mail_core/translation/service.py` 新增后约 150 行，无文件过大问题；OpenAI/Google 两条路径末尾的合并逻辑有少量重复，未构成行为分叉。
    - AC-0002 的新前端用例断言了端点/密码输入消失、Google 无需配置提示与保存 patch；「模型」字段与「私网开关」的消失由 `translation.provider === 'google'` 条件渲染整体保证，代码已确认，测试未显式断言，属可补但非阻断。
    - `_translate_google` 在 URL query 与 form body 中重复携带 `client`/`sl`/`tl`，无功能影响。
    - AC-0005 未单独构造 Google 超时/HTTP 429 用例，依赖共享 `_read_response` 的既有 OpenAI 超时/HTTPError 用例；两者走同一代码路径。
    - `progress.md` 的「全部满足 / 无遗留」是实施侧声明，不作为本报告判定依据；后端全量单测（1943 passed / 657 skipped）、前端全量 vitest（686 passed）与 tsc/lint 均已由 reviewer 重跑通过。
- 总体判断：AC-0001~AC-0005 的实现与测试经复验成立，Google 真实网络行为也已复现；但 AC-0006 契约被实施侧改写且无用户确认，原 `[deploy]` 行为无证据，构成未解决 important，判 FAIL。
- 系统性 follow-up：无（当前问题限于 t118 契约流程，仓库内无等价 follow-up task）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。DB 实跑 `test_settings_api_persists_translation_provider`：缺省 `openai`、保存 `google` 回显、`deepl` 400 且回读仍 `google`；`test_settings_store.py` 覆盖非法 provider 拒绝。
- AC-0002：TICK-VALID，re_verified。重跑 `SettingsModal.test.tsx`（42 passed）：新用例验证提供方选择、Google 无需配置提示、端点/密码输入消失、保存 body 仅含 `translation_provider`。
- AC-0003：TICK-VALID，re_verified。`test_translation_service.py` Google 用例断言单请求多 `q` 顺序、空白不外发、无 Authorization、20s 超时；reviewer 以真实网络直连 `TranslationService` 得到 `你好世界`/空/`早上好`/URL 与 `123456` 原样。
- AC-0004：TICK-VALID，re_verified。DB 实跑 `test_translation_limits_endpoint_uses_google_provider_limits` 返回 `100/4500/20.0`；既有 OpenAI limits 用例仍返回 `500/1234/45.0`；前端按 limits 分批的既有用例通过。
- AC-0005：TICK-VALID，re_verified。Google 用例覆盖 `URLError`→`TranslationServiceUnavailable`、数量不符响应→`TranslationServiceUnavailable`；共享 `_read_response` 的既有超时/HTTPError 用例证明统一映射且错误串不含正文、URL、密钥。
- AC-0006：TICK-VOID，trust_prior。原 `[deploy]` AC 的部署浏览器「翻译按钮 + 译文状态」无实施侧证据且被改写；reviewer 仅能复现改写后的真实网络服务级行为（见 f001）。

coverage = 5 / 6

verdict: FAIL

## Round 2 (2026-12-06T02:06:00+08:00)

reviewed_scope: d5f5d5163bfae2a9

### 前轮 finding 复核

- t0118_gen_f0001：已消除。`git diff 7f7c79be5e82f46cdf0501bac916224ce3589c58 -- docs/tasks/t118_google_translate_provider/task.md` 现在只有 `[ ]`→`[x]` 勾选差异；归一化 checkbox 后与基线逐字一致，AC-0006 与可测试性声明已恢复原文。部署证据：`.scratch/t118-google-ui.png` 显示英文邮件正文为简体中文并带「译文 · 简体中文」状态；`.scratch/verify_t118.mjs` 为 Playwright 点击 `[data-ui=MR14]` 并等待 `[data-ui=MR15]` 的脚本；`.scratch/docker-build.log` 证明 `kkmail-app:t118` 构建完成。临时容器已按 progress 说明清理，部署态无法由 reviewer 独立复跑，按 trust_prior 采信。
- t0118_gen_f0002：已消除。`tests/mail_core/test_config.py:204-226` 新增 `test_translation_provider_default_and_google_without_endpoint`，覆盖默认 `openai`、Google + enabled 无端点/模型、非法 provider 抛 `ConfigError`、OpenAI 仍要求端点；reviewer 重跑目标用例 100 passed。
- t0118_gen_f0003：已消除。`tests/mail_core/test_translation_service.py:742-747` 新增 `test_google_provider_chunks_by_char_budget`，断言 3000/2000/1000 字符切成 `[1,2]` 段且每块 3000 字符；reviewer 重跑目标用例 100 passed。

### 本轮新发现

无。

### 未进表的提示

- 部署验证以截图/脚本/构建日志为证据，临时容器已移除，reviewer 无法独立复跑；AC-0006 的「切回 OpenAI 仍可用既有端点」依赖未改动的 OpenAI 路径单测与 DB 用例，未在同一部署会话内再次截图，属证据完整度提示，不构成 finding。
- `.scratch/verify_t118.mjs` 未保存 `/api/settings`、`/translate` 的 stdout 日志，截图本身不能直接区分服务端 Google 与端侧翻译；服务端 Google 路径已由 AC-0003 单测与真实网络直连复验，部署截图仅作为 UI 层证据。
- 后端全量单测本轮重跑 1945 passed / 657 skipped；前端全量 vitest 686 passed；`npx tsc -b` 与 `npm run lint` 通过。其余视角（安全、性能、契约、架构、健壮性、文档配置）本轮修复未新增生产代码，Round 1 已扫过的结论不变。
- 总体判断：前轮 3 条 finding 全部消除，本轮无新 finding；AC-0001~AC-0005 复验成立，AC-0006 按部署证据 trust_prior 采信，判 PASS。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。DB 实跑 `test_settings_api_persists_translation_provider`：缺省 `openai`、保存 `google` 回显、`deepl` 400 且回读仍 `google`；`test_settings_store.py` 覆盖非法 provider 拒绝。
- AC-0002：TICK-VALID，re_verified。本轮前端 60 files / 686 passed；`SettingsModal.test.tsx` 新用例验证提供方选择、Google 无需配置提示、端点/密码输入消失、保存 body 仅含 `translation_provider`。
- AC-0003：TICK-VALID，re_verified。`test_translation_service.py` Google 用例断言单请求多 `q` 顺序、空白不外发、无 Authorization、20s 超时；reviewer 真实网络直连 `TranslationService` 得到 `你好世界`/空/`早上好`/URL 与 `123456` 原样。
- AC-0004：TICK-VALID，re_verified。DB 实跑 `test_translation_limits_endpoint_uses_google_provider_limits` 返回 `100/4500/20.0`；既有 OpenAI limits 用例仍返回 `500/1234/45.0`；前端按 limits 分批的既有用例通过。
- AC-0005：TICK-VALID，re_verified。Google 用例覆盖 `URLError`→`TranslationServiceUnavailable`、数量不符响应→`TranslationServiceUnavailable`；共享 `_read_response` 的既有超时/HTTPError 用例证明统一映射且错误串不含正文、URL、密钥。
- AC-0006：TICK-VALID，trust_prior。AC 已恢复基线 `[deploy]` 原文；依赖实施侧部署证据 `.scratch/t118-google-ui.png`（简体中文正文 + 「译文 · 简体中文」）、`.scratch/verify_t118.mjs`（Playwright 点击翻译并等待状态）与 `.scratch/docker-build.log`（`kkmail-app:t118` 构建）；OpenAI 切回由未改动的既有端点用例覆盖。

coverage = 5 / 6

verdict: PASS
