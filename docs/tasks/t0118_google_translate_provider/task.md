# Task spec

## 背景

用户希望使用 Bob 同款免费 Google 翻译，而不是只依赖 OpenAI 兼容的 LLM 端点。当前翻译服务固定按 OpenAI `/chat/completions` 协议调用，无法使用 Google 翻译的 `translate_a/t` 多 `q` 批量接口。需要新增可选的 Google 翻译提供方，同时保留现有 OpenAI 兼容路径。

## 契约区

### 范围

- 新增公开设置 `translation_provider`，取值 `openai` / `google`，缺省 `openai`；服务端校验非法值。
- 设置页翻译卡片新增「翻译服务」选择；Google 模式不要求端点、模型与 API 密钥。
- 后端 `TranslationService` 按 provider 分流：Google 使用 `https://translate.googleapis.com/translate_a/t` 多 `q` 批量请求，保留片段顺序；OpenAI 路径保持不变。
- 翻译限制接口按 provider 返回适用上限。
- 补充后端 provider 路由、Google 批量解析与设置校验测试，以及设置页选择器测试。

### 非范围

- 不实现 Google 的官方 Cloud Translation API（需要 GCP Key）。
- 不改变浏览器端侧翻译、引擎 `auto` / `browser` / `server` 分流与正文片段提取规则。
- 不保证 Google 非官方接口的长期可用性；限流或接口变更按现有失败路径报错。
- 不改 OpenAI 兼容翻译的提示词、模型或密钥存储。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：公开设置接口返回 `translation_provider`；未保存时为 `openai`，保存 `openai`/`google` 后按写入值回显，其他值被拒绝且不改变已存值。
- [x] AC-0002：设置页「翻译服务」卡片提供提供方选择（OpenAI 兼容 / Google 翻译）；选 Google 时端点、模型、私网开关与密钥字段不可编辑并说明无需配置；保存只提交该卡片中发生改动的字段。
- [x] AC-0003：`translation_provider=google` 且启用翻译时，服务端按片段顺序调用 Google 多 `q` 批量接口并返回相同数量的译文；空白片段保持原样，不外发；不要求端点、模型或 API 密钥。
- [x] AC-0004：`/api/mail/translation/limits` 在 Google 提供方下返回 Google 适用的段数与字符上限；OpenAI 提供方返回既有上限。前端按返回上限分批。
- [x] AC-0005：Google 上游超时、限流、非预期响应映射为现有明确错误类别，不把正文、URL 或凭据写入错误信息；OpenAI 提供方行为不变。
- [x] [deploy] AC-0006：真实部署下切换 Google 提供方后，英文正文经「翻译」按钮得到简体中文译文并显示译文状态；切回 OpenAI 提供方后仍能使用既有端点。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001 ~ AC-0005 可自动测试，Google 上游用 HTTP 请求桩验证批量参数与响应解析。
- AC-0006 需真实部署与外部 Google 接口，按浏览器手工验证；自动化 E2E 仍使用桩。

## 上下文区

- 关联 spec：docs/specs/inbox_ui_and_search.md
- 来源：用户请求（2026-12-06，要求复用 Bob 同款免费 Google 翻译；Bob 插件实测 `translate_a/t` 支持多 `q` 且免费）

### 有意不测

- Google 接口长期稳定性与限流阈值：属外部非官方接口，无法在仓库内保证。
- Google Cloud Translation 官方计费 API：不在本 task 范围。

### 测试策略

- 后端：settings 校验与回显；`TranslationService` 在 google provider 下构造多 `q` 请求、解析顺序响应、空白片段跳过、上游错误映射；limits 分支。
- 前端：设置页提供方选择、Google 模式字段禁用、保存 patch 与回显；分流逻辑无需改动。
- 门禁：`scripts/run-mail-core-tests.sh unit` 与相关 DB 用例、`npm test`、`npx tsc -b`、`npm run lint`、E2E、契约与敏感文档扫描。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- Google `translate_a/t` 多 `q` 响应结构：已核实（2026-12-06 本机实测）；每个 `q` 返回 `[译文, 检测语言]`，100 个 `q` 正常返回，`{{KKn}}` 占位符保留。

### 风险与回退

- 风险：Google 非官方接口可能限流或变更；单次过多 `q` 可能被拒绝。
- 回退：设置 `translation_provider=openai` 即恢复现有端点；撤回实现 commit 可移除 Google 分支。

### 依赖与约束

- 依赖现有 `TranslationService`、`/api/mail/translation/limits`、`/api/settings` 与翻译设置卡片。
- Google 请求固定域名，不引入用户可控端点；沿用统一出站网络层与既有超时/错误映射。
- Google 单次请求按段数与字符数分块，避免触发上游限制。

### Finalization 时更新的 blueprint

- `docs/specs/inbox_ui_and_search.md`：补充翻译提供方选择与 Google 批量协议。
- `docs/blueprint/testing.md`：门禁命令不变，写「无」。
