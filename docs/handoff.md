# 项目交接记录（最新）

本文件只保留当前有效一节，过时交接历史由 Git 提交记录保留。

## 2026-12-05T23:05:00+08:00 agent → developer

- 当前焦点：完成翻译服务端点规范化与私网开关隔离（`t114`）、翻译 API 密钥密码框加密入库（`t115`）及全局界面精简文案契约（`t116`），当前 `docs/tasks/` 无 `backlog`/`active` 任务、`docs/pending/` 无 `todo` 条目。
- branch：`main`
- head_commit：`d60ccbb6`
- 当前基线摘要：
    - 数据库基线：Alembic 单一基线为 `20261204_0001`（`src/mail_core/db/alembic/versions/20261204_0001_clean_slate_baseline.py`），启动与离线迁移统一由 `mail_core.db.baseline.execute_migration` 编排并经 `compare_metadata` 校验全部 30 张 ORM 表。
    - 翻译服务契约（`t114`、`t115`）：端点支持 OpenAI 兼容 base URL 自动补全为 `.../v1/chat/completions` 并回显规范化地址；提供默认关闭的「允许私有/回环端点」开关（仅作用于翻译出站，不影响 IMAP、远程图片代理与 OAuth/Graph）；翻译 API 密钥仅通过前端密码框录入并写入 `CredentialStore`（`credential_secrets` AES-GCM 密文表，固定键 `setting:translation_api_key`），接口仅返回 `translation_api_key_configured` 布尔值；设置各卡片操作反馈独立渲染。
    - 全局界面文案契约（`t116`）：设置各分页、添加/编辑账户弹窗、登录页、邮件列表、阅读器、错误边界、OAuth 回调落地页及桌面首次启动初始密码弹窗统一采用精简标签与纯状态短语，「唤出快捷键」键值右置显示，各供应商凭据获取步骤由独立按需帮助弹窗承载。
- 验证状态：
    - 已实测通过：前端 Vitest（60 files / 676 passed）、`oxlint --deny-warnings`、`npm run css:check`、`npm run openapi:check`、`scripts/export_openapi.py --check`、`tsc -b && vite build`；桌面端 Node 单测（含 `startup.test.js`、`windowOptions.test.js`）；后端 `scripts/run-mail-core-tests.sh unit` 下 `tests/mail_core/` 全部 1,922 项业务与本地协议单测；`scripts/check_doc_sensitive.py docs --check` 零违规。
    - 待本机非沙盒终端复核：`scripts/run-mail-core-tests.sh run`（Docker PostgreSQL + Dovecot 完整套件）与 `npm --prefix src/frontend run test:e2e`（Playwright 浏览器套件），二者在客户端 Seatbelt 沙盒中分别受 Docker 守护进程目录与 Chromium Mach 端口限制未拉起。
- 下一步：等待用户审阅本轮文档规范化 `git diff` 并指示后续工作。
