# kkmail

基于 mail-core 的现代化自托管多账号邮件客户端。后端为 FastAPI + PostgreSQL + Worker，前端为 React SPA（同源托管），唯一交付形态为单机单进程 Docker 容器并通过浏览器访问。

- 代码仓库：https://github.com/TuTouPower/kkmail
- 规范框架：采用 `repo_template` 自动化工作流与 Blueprint 契约体系

## 发信接入

已有账号保持原收信方式。编辑普通邮箱时可单独测试并启用 SMTP，微软账号需勾选发信权限后重新授权并保存。连接测试不会投递邮件。从侧栏打开写信、本地草稿与发件箱。提交后有 10 秒可撤销时间，服务商受理不代表已经送达。详见[账号接入](docs/specs/account_connection.md)。

## 快速开始

自托管部署请参阅 **[docs/guides/deployment.md](docs/guides/deployment.md)**。本地快速开发调试：

```bash
# 1. 准备后端环境与依赖
python3 -m venv .venv && source .venv/bin/activate
uv pip sync requirements-dev.lock

# 2. 构建前端单页应用
cd src/frontend && npm ci && npm run build && cd ../..

# 3. 配置数据库与启动服务（需本地 PostgreSQL 16）
export MAIL_CORE_DATABASE_URL="postgresql+psycopg://user:pass@127.0.0.1:5433/kkmail_mail"
export PYTHONPATH=src
python3 -m mail_core --data-dir ./.kkmail-data
```

`python3 -m mail_core --data-dir` 首次运行会在 `<data-dir>/secrets/` 自动生成所需密钥，并在 `<data-dir>/initial-password.txt` 写入一次性初始登录密码。首次登录后立即改密，改密会自动删除该文件；未改密前按密钥文件同等保护。详见 [docs/guides/security.md](docs/guides/security.md)。

## 核心安全基线

实例为**单用户架构**：登录会话 Cookie 或 Bearer API Key 是唯一安全边界。资源 UUID 即能力凭据（Capability-based），非多租户行级 ACL。详见 [docs/blueprint/conventions.md](docs/blueprint/conventions.md) 与 [docs/guides/security.md](docs/guides/security.md)。

## 文档导航

|主题|文档落点|说明|
|:---|:---|:---|
|**系统架构蓝图**|[docs/blueprint/architecture.md](docs/blueprint/architecture.md)|系统拓扑、模块分层与数据流转（长期真相）|
|**领域实体模型**|[docs/blueprint/domain.md](docs/blueprint/domain.md)|核心概念、数据库表与中英术语表|
|**工程约定与安全**|[docs/blueprint/conventions.md](docs/blueprint/conventions.md)|安全沙箱、UUID 能力模型、CSRF 与状态防损|
|**架构决策记录**|[docs/blueprint/decisions/](docs/blueprint/decisions/)|密码入库、IMAP 删除阻断、出站安全边界等重大架构取舍|
|**门禁与测试规范**|[docs/blueprint/testing.md](docs/blueprint/testing.md)|全套日常测试、端到端与契约校验命令|
|**需求规格目录**|[docs/specs/](docs/specs/)|当前生效的功能与接口规格（front matter `status: active`）|
|**部署指南**|[docs/guides/deployment.md](docs/guides/deployment.md)|Docker Compose 自托管与多环境配置手册|
|**故障排查手册**|[docs/guides/troubleshooting.md](docs/guides/troubleshooting.md)|数据库改密、常见连接与运行故障解决|
|**升级与备份**|[docs/guides/upgrade.md](docs/guides/upgrade.md)|数据备份、加密还原与数据库迁移操作|
|**安全配置指南**|[docs/guides/security.md](docs/guides/security.md)|会话吊销、反向代理受信与请求限速说明|
|**版本发布说明**|[docs/guides/release.md](docs/guides/release.md)|标签发布与产物验证指南|
|**接口数据契约**|[schemas/openapi.json](schemas/openapi.json)|统一 OpenAPI 3.1 机器可读接口契约|
|**设计系统规范**|[DESIGN.md](DESIGN.md)|视觉 Design Tokens 与交互规范|
|**编码代理指南**|[AGENTS.md](AGENTS.md)|模板分区协议与规范开发原则|
