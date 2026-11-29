---
pid: "p114"
slug: "translation_unavailable_no_in_app_settings"
status: "todo"
---
# p114 翻译报错且应用内无翻译设置入口

- 来源：用户提出（2026-11-30，附截图）。截图显示点击「翻译」后报红字「当前浏览器不支持端侧翻译，且部署未配置翻译服务。」用户原话「这个翻译为什么会报错？它浏览器里面不会使用浏览器的翻译吗？而且我没有在设置里面看见翻译的设置。」
- 内容：回答用户疑问并裁决产品改进方向。
    1. 为什么报错（机制，非代码崩溃）：翻译有且仅有两条路径，当前部署两条都不可用。
        - 端侧：`browserTranslation.ts:98-133` 使用浏览器内建 `Translator`/`LanguageDetector`（非 `window.ai`、非 `chrome.i18n`），要求桌面 Chrome 138+/Edge 148+ 且模型状态严格为 `available`（`:108-114`）；否则返回 `null` 触发回退。普通浏览器/未下载模型/8s 超时必走回退。
        - 服务端回退：`POST /api/mail/messages/{id}/translate`（`mailCore.ts:234-244` → `mail.py:635-659` → `translation/service.py:90-206`）。默认关闭（`models.py:81` `translation_enabled=False`），仓库内 `config/.env.example:164-183` 全部为注释且 `ENABLED=0`，无真实 `.env` 配置；`configured` 为假 → `_api_key()` 抛 `TranslationNotConfigured`（`service.py:119`）→ 503 → 前端 `err.status===503`（`MessageReader.tsx:476`）→ 固定文案（`:486`）。
        - 结论：功能代码、API、测试齐备；这是**部署配置缺失 + 运行环境不满足**，不是 bug，也不是未实现。
    2. 「浏览器里面不会使用浏览器的翻译吗？」——会用：优先调用浏览器内建 `Translator API`（在宿主 top-level 页面执行，sandbox iframe 无该 API），但仅当模型已 `available`；不满足才回退服务端。
    3. 「设置里没看见翻译设置」——属实：应用内无任何翻译开关 UI；只有后端环境变量（`MAIL_CORE_TRANSLATION_ENABLED` / `_ENDPOINT` / `_MODEL` / `_API_KEY*`），需部署方配置。已写入约定 `docs/blueprint/conventions.md:284`（翻译默认关闭，仅部署显式配置后启用）。
    4. 待裁决改进（未定）：(a) 翻译按钮在无可用路径时不显示或禁用，避免死路报错；(b) 在设置中新增翻译服务配置入口（端点/模型/凭据，遵循安全约定不得硬编码密钥）；(c) 优化错误文案为可操作指引（说明需支持的浏览器或联系部署方）；(d) 维持现状并向用户解释启用方式。需用户拍板。
- 关联：与 `docs/blueprint/conventions.md:282-286` 既定翻译约定相关；若改默认值或新增设置项，须同步修订约定与 `config/.env.example`。与 p115（翻译按钮位置/样式）独立，分开登记。
- 测试缺口：现有测试已覆盖 503 文案（`MessageReader.test.tsx:1352-1367`）、端侧可用零后端请求（`:1273-1285`）、端侧失败回退（`:1287-1309`）、`browserTranslation.test.ts:38-119`、`test_translation_service.py`。若裁决改可见性或加设置 UI，需补：无可用路径时按钮不渲染/禁用的组件断言；设置页翻译表单的交互与凭据不落库/不明文日志断言。
- 线索：代码 `MessageReader.tsx:404-492,589-625`、`browserTranslation.ts:98-133`、`mail.py:635-659`、`translation/service.py:90-206`、`models.py:79-87,212-218`、`config/.env.example:164-183`；约定 `docs/blueprint/conventions.md:284`。本轮只读取证，未改代码。
- 处理：未开
