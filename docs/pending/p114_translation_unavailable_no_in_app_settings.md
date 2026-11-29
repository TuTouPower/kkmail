---
pid: "p114"
slug: "translation_unavailable_no_in_app_settings"
status: "closed"
resolution: "transferred"
reason: "已核实 availability 死锁根因与用户裁决，转交 t105 修死锁、移除假绿、加设置入口与工具栏统一"
fix_ref: "t105"
---
# p114 翻译报错且应用内无翻译设置入口

- 来源：用户提出（2026-11-30，附截图）。截图显示点击「翻译」后报红字「当前浏览器不支持端侧翻译，且部署未配置翻译服务。」用户原话「这个翻译为什么会报错？它浏览器里面不会使用浏览器的翻译吗？而且我没有在设置里面看见翻译的设置。」
- 内容：回答用户疑问并裁决产品改进方向。
    1. 根因（**代码 bug：端侧翻译路径死锁**，2026-11-30 深挖推翻本条早期「非 bug、仅配置缺失」结论）：
        - Chrome 官方文档（`developer.chrome.com/docs/ai/translator-api`）明确：出于隐私，Translator API 对**所有语言对一律返回 `downloadable`**，只有某站点为该语言对实际调用过 `Translator.create()` 后才变为 `available`。
        - 你的代码 `browserTranslation.ts:108-114`：`Translator.availability(...)` 仅在结果严格等于 `'available'` 时才继续，否则 `return null`，**永不调用 `create()`**。于是形成死锁：Chrome 因未 create 报 `downloadable` → 代码因 `downloadable` 不 create → 端侧路径在正常浏览器 100% 不可达。这不是「浏览器不支持」，是守门条件用错。
        - 正确做法：`downloadable`/`downloading` 时调用 `create()` 触发语言包下载（点翻译按钮即 Chrome 要求的 user activation），监听 `downloadprogress`；原注释「只在 available 用以免几百 MB 阻塞」基于 `availability()` 能反映真实就绪状态的错误假设，与 Chrome 语义冲突。
        - 测试假绿：`browserTranslation.test.ts:24` 与 `MessageReader.test.tsx:16-29` 把 `availability()` stub 成 `'available'`，覆盖了真实浏览器永不发生的路径，故全绿漏过。
    2. 失败链：端侧死锁返回 `null` → 回退后端 `POST /api/mail/messages/{id}/translate`（`mailCore.ts:234-244` → `mail.py:635-659` → `translation/service.py:90-206`）→ 后端默认关闭（`models.py:81` `translation_enabled=False`，`config/.env.example:164-183` 全注释、无真实 `.env`）→ `configured` 假 → `_api_key()` 抛 `TranslationNotConfigured`（`service.py:119`）→ 503 → 前端 `err.status===503`（`MessageReader.tsx:476`）→ **固定文案**（`:486`）。该文案不区分真实原因，把「代码主动放弃」谎报为「浏览器不支持」，误导用户。
    3. 浏览器侧两种可能（均非根因）：`self.Translator` 不存在（非 Chrome 138+/Edge 148+ 桌面版、移动端、Firefox/Safari），或存在但 `availability()` 为 `downloadable`；两者都落入同一死锁/回退链。
    4. 「浏览器里面不会使用浏览器的翻译吗？」——**不会复用浏览器右键的 Google 整页翻译**。两者是不同机制：右键「翻译成中文」是浏览器 UI 层整页翻译，走浏览器厂商云服务，网页 JS 无法调用；本项目调用的是另一套实验性 Web API `self.Translator`/`LanguageDetector`（`browserTranslation.ts:2-10,47-53`），仅桌面 Chrome 138+/Edge 148+ 提供，且需经 `Translator.create()` 触发语言包下载后才能用（见根因 1，非 `availability()==='available'` 即可用）。用户 2026-11-30 追问「我在这个浏览器里面右键谷歌翻译好好的，为什么你不行？」——非浏览器无能力，而是网页无法借用右键翻译，且端侧实现有死锁、后端服务默认关闭。
    5. 「设置里没看见翻译设置」——属实：应用内无任何翻译开关 UI；只有后端环境变量（`MAIL_CORE_TRANSLATION_ENABLED` / `_ENDPOINT` / `_MODEL` / `_API_KEY*`），需部署方配置。已写入约定 `docs/blueprint/conventions.md:284`（翻译默认关闭，仅部署显式配置后启用）。
    6. 裁决（2026-11-30 用户拍板）：**在设置中新增翻译服务配置入口**（原方向 b）。用户原话「你设置界面里面根本没有翻译的设置，你这东西不需要加上吗？」。即把后端翻译服务的配置项挪到应用内设置 UI（端点/模型/凭据，遵循安全约定不得硬编码密钥、不明文日志），使用户无需改部署环境变量即可启用；或提供等价的用户可配置入口。改默认值/新增设置项须同步修订 `docs/blueprint/conventions.md:284` 与 `config/.env.example`。
    7. **修复范围必须含代码 bug 本身**（根因 1）：仅加设置入口不修死锁，则支持 `Translator` 的浏览器端侧路径依旧 100% 失效。需一并修 `browserTranslation.ts` 的 `availability()` 守门（按 `downloadable`/`downloading` 走 `create()` + `downloadprogress` + user activation），并移除测试里把 `availability()` 假 stubs 成 `'available'` 的假绿（`browserTranslation.test.ts:24`、`MessageReader.test.tsx:16-29`），补真实 `downloadable` 场景用例。
    8. 配套（非核心）：无可用路径时按钮禁用/隐藏、错误文案改为可操作指引（当前固定文案谎报为「浏览器不支持」）。
- 关联：与 `docs/blueprint/conventions.md:282-286` 既定翻译约定相关；若改默认值或新增设置项，须同步修订约定与 `config/.env.example`。与 p115（翻译按钮位置/样式）独立，分开登记。
- 测试缺口：现有测试看似覆盖 503 文案（`MessageReader.test.tsx:1352-1367`）、端侧可用零后端请求（`:1273-1285`）、端侧失败回退（`:1287-1309`）、`browserTranslation.test.ts:38-119`、`test_translation_service.py`，但端侧相关用例把 `availability()`/`Translator` stub 成 `'available'` 或可用，是**假绿**——真实浏览器下 `availability()` 恒为 `downloadable`，死锁路径无任何用例。需补：`availability()` 返回 `downloadable` 时走 `create()` + 下载进度 + user activation 的用例；移除假 stubs；无可用路径时按钮禁用/隐藏的组件断言；设置页翻译表单交互与凭据不落库/不明文日志断言。
- 线索：代码 `MessageReader.tsx:404-492,589-625`、`browserTranslation.ts:98-133`、`mail.py:635-659`、`translation/service.py:90-206`、`models.py:79-87,212-218`、`config/.env.example:164-183`；约定 `docs/blueprint/conventions.md:284`。本轮只读取证，未改代码。
- 处理：t105；resolution=transferred；reason=已核实 availability 死锁根因与用户裁决，转交 t105 修死锁、移除假绿、加设置入口与工具栏统一
