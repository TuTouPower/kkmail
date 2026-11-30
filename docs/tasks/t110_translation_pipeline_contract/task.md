# Task spec

## 背景

正文翻译存在两套互不知情的输入契约：前端 `extractVisibleTextSegments` / `splitPlainText` 生成片段后原样发送，后端 `TranslationService._validate` 拒绝任何含 `<`/`>` 的片段、空白片段、超过 500 段或总字符超限的请求。纯文本引用邮件（`> 原文`）、含比较符号的正文与长 newsletter 因此必然 422，前端只显示“翻译失败，请重试。”，重试重复失败。

配置面同样分裂：`translation_target_lang` 是可写环境变量与公开设置，但服务端 system prompt 固定简体中文、浏览器路径固定 `zh-CN` 且把全部拉丁文本判为 `en`；用户改配置后返回的 `target_lang` 与实际译文不一致，法语/德语会以错误源语言调用 Chrome Translator。前端允许 600s 翻译超时，但 `translateMessage` 走 30s 默认客户端超时。t105 移除 LanguageDetector 后，active spec 与前端测试仍在 stub 该 API；同时 t105 改路由签名后，t103 的 API 测试仍用零参替换，full PG 门禁必红。

根因是“可见片段提取/限制/目标语言/超时”没有单一契约，前端与后端各自定义真相。按开发铁律，建立唯一翻译请求契约，删除不生效的配置，源语言检测不再伪装，测试与 spec 同步到真实实现。

## 契约区

### 范围

- 片段契约：后端接受任意可见纯文本片段，含 `<`/`>` 与引用前缀；空白片段原样返回、保持索引；只拒绝控制字符与真正超限的请求。
- 长正文：前端按段数与字符上限分块多次调用，合并结果保持原文顺序；超过 500 段或大批字符不再 422。
- 目标语言：废除 `translation_target_lang` 配置面（环境变量、Pydantic 字段、公开设置、白名单、文档），固定 `zh-CN` 为唯一目标；API `target_lang` 恒为 `zh-CN`。
- 源语言：拉丁脚本不再一律返回 `en`。LanguageDetector 仅在 `availability() === 'available'` 时使用且绝不触发下载；不可用时回退服务端；两者都不可用时给出可操作提示。`checkBrowserTranslation` 仍可显式测试 en→zh。
- 超时：`translation_timeout_s` 上限与前端请求超时使用同一契约值；服务端允许的配置不会早于客户端被中止。
- 测试修复：重写 `test_translation_api.py` 的 TranslationService 替换，使其匹配 `TranslationService(config=...)`；移除 LanguageDetector 假 stub 或改为仅覆盖“可用才使用”的真实语义；active spec 与 conventions 同步。

### 非范围

- 翻译质量评分、语言对覆盖与自动翻译。
- 服务端 OpenAI-compatible 协议扩展与凭据存储。
- 正文渲染、图片授权与阅读器工具栏布局（t111 负责前端交互）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：包含 `>` 引用行、`<`/`>` 普通文本与内部空白段的邮件可成功翻译；空白片段原样保留，译文索引与原文一一对应，不再返回 422。
- [ ] AC-002：超过 500 段或总字符超过单批上限的长正文由前端分块多次请求并合并，结果顺序与原文一致；后端仍对真正超限的单批请求返回可解释的 422。
- [ ] AC-003：系统不再接受或读取 `translation_target_lang` 配置；环境变量、公开设置白名单、Pydantic 模型与文档中不再存在该键；所有翻译响应 `target_lang` 固定 `zh-CN`，服务端 prompt 与浏览器路径一致。
- [ ] AC-004：拉丁脚本正文在 LanguageDetector 不可用时不会以 `en` 调用 Chrome Translator，而是回退服务端；LanguageDetector 可用时按真实检测语言调用；两者都不可用时显示可操作配置提示。`Bonjour le monde` 不得被固定判为 `en`。
- [ ] AC-005：`translation_timeout_s` 的允许上限与前端翻译请求超时一致；配置为允许上限且服务端在接近上限时返回结果，客户端不会提前中止。
- [ ] AC-006：`tests/mail_core/test_translation_api.py` 使用匹配当前签名的替换并全绿；相关翻译用例进入 full PG 门禁矩阵；前端测试不再 stub 已被移除的 LanguageDetector 行为。
- [ ] AC-007：后端完整 PG 套件、前端测试与项目门禁全量通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-004 的真实浏览器语言包下载不在自动门禁：用 LanguageDetector/Translator stub 覆盖 `available`、非 `available` 与无 API 三态，真实 Chrome 行为由 t105 AC-009 的部署冒烟承接。
- 其余 AC 全部可自动测试。

## 上下文区

- 关联 spec：docs/specs/inbox_ui_and_search.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已实测 `_validate(["> quoted"])`、`_validate(["a < b"])`、`_validate(["a", "   "])` 均抛 `TranslationInputError`，`translate_endpoint` 测试因 lambda 签名 2 failed。

### 有意不测

- 翻译质量与多语言质量评分：不属于本 task 的契约正确性。
- 真实第三方模型差异：服务端协议契约沿用 t103 已验证 spike。

### 测试策略

- 后端：扩展现有 `test_translation_service.py`，覆盖含尖括号、引用、空白、分块边界、目标语言移除、超时上限。
- 前端：扩展 `browserTranslation.test.ts`、`mailTranslation.test.ts`、`translationProvider.test.ts`，覆盖 Latin 回退、LanguageDetector 可用/不可用、长正文分块。
- API：修复 `test_translation_api.py` 并纳入 `docs/blueprint/testing.md` 门禁矩阵（与 t112 协同）。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。Chrome Translator/LanguageDetector 的 availability 语义已在 t105 核实。

### 风险与回退

- 风险：废除 target_lang 配置属破坏性变更；Latin 回退服务端会让未配置服务端的用户失去英语端侧翻译；分块可能增加请求次数与费用。
- 回退：撤回实现 commit；恢复 target_lang 配置与旧片段校验；前端恢复单次请求。

### 依赖与约束

- 无前置 task 依赖；与 t111 共享前端文件但职责分离（t111 负责设置 UI/弹层）。
- 约束：翻译正文不得含 HTML/隐藏内容；凭据不回显、不写日志；零兼容负担，直接移除失效配置键。

### Finalization 时更新的 blueprint

- `docs/specs/inbox_ui_and_search.md`：翻译契约改为可见纯文本片段、固定 zh-CN、Latin 回退与分块上限。
- `docs/blueprint/conventions.md`：第十六节翻译约定更新。
- `config/.env.example`：删除 `MAIL_CORE_TRANSLATION_TARGET_LANG`，更新超时上限说明。
- `docs/blueprint/testing.md`：翻译服务/API 门禁用例。
