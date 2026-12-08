# Task spec

## 背景

正文翻译存在两套互不知情的输入契约：前端 `extractVisibleTextSegments` / `splitPlainText` 生成片段后原样发送，后端 `TranslationService._validate` 拒绝任何含 `<`/`>` 的片段、空白片段、超过 500 段或总字符超限的请求。纯文本引用邮件（`> 原文`）、含比较符号的正文与长 newsletter 因此必然 422，前端只显示“翻译失败，请重试。”，重试重复失败。实际字符限额由环境与 DB 设置合成，前端请求前不知道有效值；只按数组分批也无法处理单个片段超限；Python `len` 与 JS `.length` 对非 BMP 字符计量不同。

配置面同样分裂：`translation_target_lang` 是可写环境变量与公开设置，但服务端 system prompt 固定简体中文、浏览器路径固定 `zh`（API 元数据写 `zh-CN`）且把全部拉丁文本判为 `en`；用户改配置后返回的 `target_lang` 与实际译文不一致，法语/德语会以错误源语言调用 Chrome Translator。前端允许 600s 翻译超时，但 `translateMessage` 走 30s 默认客户端超时，服务端整批时限与客户端计时也未区分。t105 移除 LanguageDetector 后，active spec 与前端测试仍在 stub 该 API；t105 改路由签名后，t103 的 API 测试仍用零参替换，full PG 门禁必红。

根因是“可见片段提取/有效限额/目标语言/源语言/超时”没有单一契约，前端与后端各自定义真相。按开发铁律，建立唯一翻译请求契约，废除不生效的配置，源语言检测不再伪装，测试与 spec 同步到真实实现。

## 契约区

### 范围

- 片段契约：后端接受任意可见纯文本片段，含 `<`/`>` 与引用前缀；空白片段作为恒等项原样返回、保持索引且不外发上游；只拒绝 NUL 等除 `\t`/`\n`/`\r` 外的 C0/C1 控制字符与真正超限的请求；换行/制表作为普通空白保留。前端提取器跳过纯空白节点，只发送非空可见文本，保留 `textContent` 写回的安全测试。
- 有效限额：服务端暴露/返回当前生效的段数与字符上限（环境与 DB 设置合成后的值）；Python 与 JS 按 Unicode 码点统一计量；前端按有效上限分块，并处理单个片段超限（按句子/空白切分并以稳定占位符回填）；非 BMP、恰好卡边界、长单段、中途失败/切信取消均有定义。
- 目标语言：废除 `translation_target_lang` 运行时字段、环境变量、公开设置白名单、部署示例与 active spec 表述；固定简体中文为唯一目标。浏览器内部语言标记为 `zh`，API 响应 `target_lang` 保留并恒为 `zh-CN`；历史 task/review 文档不纳入符号扫描；存量 DB 键在升级时清理，写入被拒绝。
- 源语言：拉丁脚本不再一律返回 `en`。LanguageDetector 仅在 `availability() === 'available'` 时使用且绝不触发下载；不可用时回退服务端；两者都不可用时给出可操作提示。`checkBrowserTranslation` 仍可显式测试 en→zh；自测成功不代表阅读页正文路径成功，必须有独立反馈。已知语言对触发 Translator 下载的契约继续保留。
- 超时：`translation_timeout_s` 在环境与 DB 设置间共用校验；定义服务端整批时限、客户端等待余量与分批总时限/取消规则；服务端允许的配置不会早于客户端被中止，接近上限仍可返回，超限结算为明确错误。
- 测试修复：重写 `test_translation_api.py` 的 TranslationService 替换，使其匹配 `TranslationService(config=...)`；更新 LanguageDetector/Translator 测试为“可用才检测、绝不触发 detector 下载”，保留已知语言对下载契约；active spec、conventions 与 `.env.example` 同步。

### 非范围

- 翻译质量评分、语言对覆盖与自动翻译。
- 服务端 OpenAI-compatible 协议扩展与凭据存储。
- 正文渲染、图片授权与阅读器工具栏布局（t111 负责前端交互）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：包含 `>` 引用行、`<`/`>` 普通文本与内部空白段的邮件可成功翻译；空白片段原样保留、索引一一对应且不外发上游，不再返回 422；`\t`/`\n`/`\r` 保留，除它们外的控制字符被拒绝；阅读器只外发非空可见文本，HTML 标签/隐藏内容/链接目标不外发，写回仍经 `textContent` 安全路径。
- [x] AC-0002：前端使用服务端生效的段数与字符上限分块；超过 500 段、总字符超限、单个片段超限、非 BMP 字符、恰好卡边界的长正文均能得到完整译文或类别明确的失败；单段切分后按索引回填原节点，中途失败/切信取消不产生半写正文。
- [x] AC-0003：系统不再接受或读取 `translation_target_lang`；运行时字段、环境变量、公开设置白名单、部署示例与 active spec 中不再存在该键；存量 DB 键升级时清理且再次写入被拒绝；API `target_lang` 保留并固定 `zh-CN`，浏览器内部语言标记固定 `zh`；历史 task/review 文档不被误判。
- [x] AC-0004：拉丁脚本正文在 LanguageDetector 不可用时不会以 `en` 调用 Chrome Translator，而是回退服务端；LanguageDetector 可用时按真实检测语言调用且不触发 detector 下载；两者都不可用时显示可操作配置提示。`Bonjour le monde` 不得被固定判为 `en`；自测成功但正文路径仍需回退时有明确反馈；已知语言对触发 Translator 下载的测试保留。
- [x] AC-0005：`translation_timeout_s` 在环境与 DB 设置间使用同一校验；服务端整批时限、客户端等待余量与分批总时限有明确契约；配置为允许上限且服务端在接近上限时返回结果，客户端不会提前中止；超限返回类别明确错误。
- [x] AC-0006：`tests/mail_core/test_translation_api.py` 使用匹配当前签名的替换并全绿；翻译服务/API 用例可被 full PG 门禁命令收集并通过（矩阵文档与 JUnit 取证由 t112 维护）；前端测试覆盖 LanguageDetector 可用、不可用、无 API 三态及不触发 detector 下载。
- [x] AC-0007：后端完整 PG 套件、前端测试与项目门禁全量通过；门禁命令与取证口径按 `docs/blueprint/testing.md` 与本 task 测试策略执行。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0004 的真实浏览器语言包下载不在自动门禁：用 LanguageDetector/Translator stub 覆盖 `available`、非 `available`、无 API 三态，已知语言对下载路径保留；真实 Chrome 行为由 t105 AC-0009 的部署冒烟承接，并新增 detector 守门与 Latin 回退的自动用例。
- 其余 AC 全部可自动测试。

## 上下文区

- 关联 spec：docs/specs/inbox_ui_and_search.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已实测 `_validate(["> quoted"])`、`_validate(["a < b"])`、`_validate(["a", "   "])` 均抛 `TranslationInputError`，`translate_endpoint` 测试因 lambda 签名 2 failed。Codex 审阅 110-01..110-05 已纳入本规格（见 progress.md）。

### 有意不测

- 翻译质量与多语言质量评分：不属于本 task 的契约正确性。
- 真实第三方模型差异：服务端协议契约沿用 t103 已验证 spike。
- 真实 Chrome 语言包下载：由 t105 部署冒烟承接；本 task 只覆盖 detector 守门与回退。

### 测试策略

- 门禁口径：后端 full PG 用 `scripts/run-mail-core-tests.sh run`；模板/前端/桌面/敏感扫描用 `docs/blueprint/testing.md` 的 `test_cmd`；黑盒用 `blackbox_verify`。未执行项必须在 `progress.md` 记录命令、跳过原因与替代证据。
- 后端：扩展现有 `test_translation_service.py`，覆盖含尖括号、引用、空白三态、有效限额、单段切分、非 BMP、边界、目标语言移除、存量 DB 键拒绝、超时上限。
- 前端：扩展 `browserTranslation.test.ts`、`mailTranslation.test.ts`、`translationProvider.test.ts`，覆盖 Latin 回退、LanguageDetector 可用/不可用、不触发 detector 下载、长正文分块、取消。
- API：修复 `test_translation_api.py` 并确保可被 full PG 门禁收集；`docs/blueprint/testing.md` 矩阵与 JUnit 取证由 t112 维护。
- 全量门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。Chrome Translator/LanguageDetector 的 availability 语义已在 t105 核实；有效限额来源在仓库内可枚举。

### 风险与回退

- 风险：废除 target_lang 配置属破坏性变更；Latin 回退服务端会让未配置服务端的用户失去英语端侧翻译；分块可能增加请求次数与费用；单段切分可能降低译文连贯性。
- 回退：撤回实现 commit；恢复 target_lang 配置与旧片段校验；前端恢复单次请求。

### 依赖与约束

- 本 task 是 t106/t107/t108/t109/t111/t112 的共享 full PG/门禁基线，需先合入；与 t111 冲突（同一前端设置/翻译文件边界），与 t106 冲突（设置端与服务端端点校验相邻）。
- 约束：翻译正文不得含 HTML/隐藏内容；凭据不回显、不写日志；零兼容负担，直接移除失效配置键；修改文本写回必须保持 `textContent` 路径。

### Finalization 时更新的 blueprint

- `docs/specs/inbox_ui_and_search.md`：翻译契约改为可见纯文本片段、固定 zh-CN、Latin 回退、有效限额分块与超时预算。
- `docs/blueprint/conventions.md`：第十六节翻译约定更新（LanguageDetector 可用才用、不触发下载、目标语言固定）。
- `config/.env.example`：删除 `MAIL_CORE_TRANSLATION_TARGET_LANG`，更新超时上限说明。
- `docs/blueprint/testing.md`：不更新；翻译门禁矩阵与 JUnit 取证由 t112 负责。
