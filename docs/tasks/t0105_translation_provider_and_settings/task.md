# Task spec

## 背景

t103 交付的正文翻译在正常浏览器 100% 不可用，根因是代码缺陷而非部署缺失。`browserTranslation.ts:108-114` 只在 `Translator.availability()` 严格返回 `'available'` 时才调用 `create()`，但 Chrome 出于隐私对所有语言对一律返回 `downloadable`，只有站点真正 `create()` 过才变 `available`——形成「不 create→永不 available→永不 create」死锁，端侧路径全灭。回退服务端默认关闭，前端把 503 固定谎报为「当前浏览器不支持端侧翻译」。测试把 `availability()` stub 成 `'available'`（`browserTranslation.test.ts:24`、`MessageReader.test.tsx:16-29`），覆盖真实浏览器永不发生的路径，全绿假象掩盖死锁。此外应用内无任何翻译设置入口，翻译按钮样式与右上角工具栏按钮两套。按开发铁律，从根因修正：统一 TranslationProvider 抽象与正确下载流程、移除假绿、补齐用户可配置入口、迁移按钮至统一动作原语，不打补丁。

## 契约区

### 范围

- 修正 `browserTranslation.ts` 的 `availability()` 守门：`downloadable`/`downloading` 时调用 `create()` 触发语言包下载，监听 `downloadprogress`，依赖 user activation（点击翻译按钮）。
- 移除测试假 stubs，补真实 `downloadable` 下载路径用例。
- 建立统一 TranslationProvider 抽象，配置驱动引擎选择（端侧/服务端），移除隐式双路径硬编码。
- 应用内设置 UI 暴露翻译服务配置入口（端点、模型、凭据引用），凭据不硬编码、不明文日志，遵循 `config/.env.example` 既有约定。
- 翻译按钮从正文发件人行迁至右上角工具栏，位于深色/亮色切换按钮左侧，与已读/未读等按钮统一为同一动作原语样式（36×36 图标按钮、含 loading/disabled/error 状态）。
- 错误文案改为可操作指引，不再固定谎报「浏览器不支持」。
- 修订 `docs/blueprint/conventions.md:284` 与 `config/.env.example`。

### 非范围

- 邮件主题、信头、附件、图片内文字翻译，自动翻译、双语并排、目标语言选择器（沿用 t103）。
- 译文持久化与全文检索、远程图片代理改造（既有边界）。
- 翻译质量评分与其他语言组合验证（沿用 t103 有意不测）。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：`availability()` 返回 `downloadable` 时，点击翻译触发 `Translator.create()` 并展示下载进度，语言包就绪后译出正文；端侧路径不向任何服务端发送正文。
- [x] AC-0002：`availability()` 返回 `downloading` 时，点击翻译等待下载完成并给出进度反馈，不直接放弃返回 null。
- [x] AC-0003：`Translator` API 不存在或 `availability()` 返回 `unavailable` 时，按配置回退到服务端点；服务端点未配置时显示可操作指引（提示在哪里配置或改用支持的浏览器），不再显示「当前浏览器不支持端侧翻译」这类固定谎报文案。
- [x] AC-0004：设置界面提供翻译服务配置入口（端点、模型、凭据引用）；用户填入后无需改部署环境变量即可启用服务端翻译；凭据不明文存储、不写入日志，不硬编码任何默认值或密钥。
- [x] AC-0005：翻译入口位于阅读页右上角工具栏，在深色/亮色切换按钮左侧，与已读/未读按钮使用同一动作原语样式（36×36 图标按钮）。
- [x] AC-0006：翻译按钮的 loading/disabled/error 状态在统一图标按钮上有可访问表达（`aria-label`/`title`/`disabled`）；「翻译中…」时可继续阅读原文，重复点击不提交第二个请求。
- [x] AC-0007：切信晚到响应丢弃、原文/译文切换、图片授权与深浅色视图保留行为不回归（回归 t103）。
- [x] AC-0008：测试不再把 `availability()`/`Translator` stub 成 `'available'` 或永久可用；补 `downloadable` 返回时的 create+下载进度+user activation 真实路径用例，假绿被移除且新用例在缺陷代码上会失败。
- [x] [deploy] AC-0009：在支持 Translator API 的桌面浏览器上，首次翻译能完成语言包下载并译出简体中文；在配置服务端点的部署上，回退路径经设置入口启用后译出且正文片段外发范围符合 t103 边界。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- AC-0001/AC-0002：`availability()` 返回 `downloadable`/`downloading` 的分支与 `create()` 调用、进度监听用组件测试 stub 覆盖（stub 的是 API 返回值语义，不是把结果固定成 `'available'`）；真实下载行为由 AC-0009 覆盖。
- AC-0009：端侧真实下载与服务端点依赖运行环境，在支持 Translator API 的桌面浏览器与配置后端点的测试部署各执行一次合成邮件冒烟，保留脱敏结果。
- 其余 AC 全部可自动测试。

## 上下文区

- 关联 spec：docs/specs/inbox_ui_and_search.md
- 来源：p114、p115（2026-11-30 用户实报、裁决与根因深挖；Chrome 官方文档确认 `availability()` 对所有语言对返回 `downloadable` 的语义；核实为 t103 遗留 follow-up，无等价 effective task）。

### 有意不测

- 翻译质量与其他语言组合：沿用 t103。
- 浏览器内建 Google 整页翻译复用：网页 JS 无法调用浏览器 UI 层翻译，非本 task 可行范围。

### 测试策略

- 重构 `browserTranslation.test.ts` 与 `MessageReader.test.tsx` 的翻译用例，移除假 stubs，按真实 API 语义覆盖 `downloadable`/`downloading`/`unavailable`/无 API 四态。
- 设置页新增翻译表单的交互测试与凭据安全断言（不明文日志、不落库）。
- 工具栏按钮迁移后的样式/状态与窄屏不重叠断言（复用 `reader_toolbar.spec.ts`）。
- 按 AC-0009 做真实环境冒烟。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无。Translator API 的 `availability()` 语义、user activation 要求、语言包下载机制已由 Chrome 官方文档核实；回退服务 OpenAI-compatible 契约沿用 t103 已验证 spike。

### 风险与回退

- 风险：语言包首次下载体积大可能阻塞阅读器，需进度反馈与可取消；设置入口暴露凭据配置需防泄漏；按钮迁移触及工具栏布局窄屏回归。
- 回退：撤回实现 commit，恢复 t103 的翻译实现与固定文案；翻译配置仍可由部署环境变量控制，用户数据不受影响。

### 依赖与约束

- 依赖：t103 已合入；与 t104（均改 MessageReader.tsx 与 components.css）冲突，不可并行。
- 约束：保留 t103 的正文净化、iframe 沙箱、CSP、正文片段外发边界与凭据脱敏；凭据仅由用户提供，不硬编码默认值；兼容 Web 与 Electron。

### Finalization 时更新的 blueprint

- `docs/blueprint/conventions.md`：第十六节翻译约定改为统一 TranslationProvider 抽象与正确下载流程、设置入口契约、错误文案可操作化；`config/.env.example` 同步设置项说明。
