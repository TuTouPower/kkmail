# 部署

kkmail 只有一种服务端形态：mail-core API + worker + PostgreSQL，SPA 由 API 同源提供。

## Docker Compose

kkmail 提供两种**互斥**的运行形态，通过不同的 compose 文件区分，绝不存在同时启用两套 Worker 的路径：

- **单机默认（嵌入式单进程）**：`docker-compose.embedded.yml`，API 与 Worker 在同一 Python 进程，进程自身先执行迁移再启动（此形态为单机自托管的推荐入口）。
- **分布式扩展（可选）**：`docker-compose.mail-core.yml` + `--profile distributed`，API 与 Worker 为独立容器，面向多机 / 高吞吐。

两个文件使用相同的 `kkmail_mail_core_pg` / `kkmail_mail_core_blobs` 数据卷，可在两种模式间安全切换并沿用数据。请使用各自对应的部署脚本切换模式（所有命令均显式带 `-f`，避免误用默认文件）：

- **切入或升级单机默认（嵌入式）**：执行 `scripts/deploy_embedded.sh`。脚本会先构建 `app` 镜像（构建失败不中断现网容器），再仅停止并移除冲突的分布式计算容器（`kkmail-mail-core-api`、`kkmail-mail-core-worker`），保留共享的 `kkmail-mail-core-pg` 容器及 `kkmail_mail_core_pg` / `kkmail_mail_core_blobs` 数据卷，最后启动 `docker-compose.embedded.yml` 并等待 `/ready`。不要对分布式栈执行 `down --remove-orphans` 拆除共享数据库或数据卷。
- **切入或升级分布式扩展**：执行 `scripts/deploy_mail_core.sh`。脚本在预检、密封备份与新镜像构建完成后、执行 `migrate` 之前，会停止并移除可能运行的嵌入式 `kkmail-mail-core-app` 容器并执行 `stop api worker`，确保单写者迁移并保留原有 `kkmail_mail_core_pg` / `kkmail_mail_core_blobs` 数据卷。

两份 compose 文件均使用 Compose Specification，**不写**顶层 `version:`（该字段在现代 Docker Compose 中已废弃并被忽略）。

```bash
export POSTGRES_PASSWORD="$(openssl rand -hex 16)"
export MAIL_CORE_SECRET_KEY="$(openssl rand -hex 32)"
export MAIL_CORE_LOGIN_PASSWORD='<强密码>'            # 或 MAIL_CORE_LOGIN_PASSWORD_HASH（bcrypt）
export MAIL_CORE_BLOB_KEY_V1="$(python3 -c 'import os,base64;print(base64.b64encode(os.urandom(32)).decode())')"
export MAIL_CORE_BACKUP_KEY="$(python3 -c 'import os,base64;print(base64.b64encode(os.urandom(32)).decode())')"

# 单机默认（推荐）：单进程 + 内嵌 Worker，迁移先于业务写入
docker compose -f docker-compose.embedded.yml up --build -d
# 或使用部署脚本（先构建 app，再仅退场分布式计算容器，保留 PG 与数据卷并等待 /ready）
scripts/deploy_embedded.sh

# 或分布式扩展（可选）：迁移、API、独立 Worker 分离
docker compose -f docker-compose.mail-core.yml --profile distributed up --build -d api worker
# 分布式栈的完整 push/备份/停用嵌入式或旧计算容器/迁移/回滚流程见 scripts/deploy_mail_core.sh
```

- 默认访问：`http://127.0.0.1:37281`。默认只把 API（主机 **37281**→容器 8000）和 PostgreSQL（主机 **5433**→容器 5432）发布到 `127.0.0.1`。若需通过本机 `.local` 主机名从局域网访问 API，设置 `MAIL_CORE_HOST_BIND=0.0.0.0` 后再启动 Compose，并访问 `http://<hostname>.local:37281`；这会监听主机 IPv4 接口。不要将端口直接暴露到公网，远程访问应放在 TLS 反向代理之后。文件里的 `imap` 服务是测试用 Dovecot 夹具（动态 `127.0.0.1` 端口，由测试会话管理），部署时不要启动它（上面的命令只启动 `api` / `worker` 及其依赖）。
- 仓库不提供任何默认值。`POSTGRES_PASSWORD`、`MAIL_CORE_SECRET_KEY`、`MAIL_CORE_BLOB_KEY_V1`、`MAIL_CORE_BACKUP_KEY` 缺失时 compose 直接报错；登录密码（`MAIL_CORE_LOGIN_PASSWORD_HASH` 或 `MAIL_CORE_LOGIN_PASSWORD`）缺失时 API 进程拒绝启动。
- 可选：`MAIL_CORE_API_KEYS` 配置供脚本 / 集成使用的 Bearer Key（见 [docs/guides/security.md](security.md) 的「认证」与「授权模型」章节）。
- `MAIL_CORE_BACKUP_KEY` 必须与 blob 密钥不同。密钥丢失 = 已归档邮件与凭据无法解密，请离线保存。
- 局域网 HTTP 部署继续可用。会话 Cookie 的 Secure 属性按请求 scheme 自动推导（无配置项）：经 HTTP 访问时不带 Secure、会话可正常保持；经 HTTPS 访问时自动带 Secure。HTTP 不加密会话 Cookie；同一网络中能够监听流量的设备可能读取 Cookie。仅在可信局域网使用 HTTP；敏感远程访问应经过 TLS 反向代理，届时 Secure 自动生效。
- `migrate` 服务先执行 `alembic upgrade head`，`api` / `worker` 在其成功后启动（distributed `api` 在 Compose 中硬编码固定 `MAIL_CORE_SKIP_MIGRATIONS=1` 与 `MAIL_CORE_EMBEDDED_WORKER=0`，不可通过环境变量覆盖；独立 worker 实例 ID 为 `distributed-worker-1`。如需单进程模式，请使用 `docker-compose.embedded.yml`）；`/ready` 会在数据库不可达、schema 未到 head 或 LISTEN 未就绪时返回 503。

### 存活探针、`/tmp` tmpfs 与故障恢复责任

- **隔离 `/tmp` tmpfs**：`app`、`api`、`worker` 服务均挂载 `tmpfs: ["/tmp:rw,nosuid,nodev,size=16m"]`，使 Worker 存活戳文件（`/tmp/kkmail-worker-liveness.json`）在内存中原子刷新，避免宿主磁盘写抖动阻塞探针。
- **Worker 主循环内建看门狗 + `restart: unless-stopped`**：独立心跳线程内置主循环停滞看门狗（`MAIL_CORE_WORKER_WATCHDOG_TIMEOUT`，默认按健康检查/空闲等待上界自动派生，设为 `0` 可禁用）。若 Worker 主循环超过阈值未推进，进程记录 `CRITICAL` 日志并立即退出（`os._exit(1)`），由 Docker Compose 的 `restart: unless-stopped` 直接拉起新容器（无需挂载特权 `docker.sock`）。
- **外部编排器对其他 `unhealthy` 状态的责任**：Docker 原生 `restart: unless-stopped` 仅在容器进程退出时重启，不会因健康检查变为 `unhealthy` 而自动重启仍在运行的容器。对于数据库异常、API 进程外部卡死等导致容器持续 `unhealthy` 但未主动退出的故障，自动重启与告警处置由外部编排器或运维监控系统负责（例如 systemd / Kubernetes / Nomad 重启策略或人工执行 `docker compose restart`）。

## 基础镜像基线（离线可复现构建）

`Dockerfile.mail-core` 的 `FROM` 使用平台无关的 tag（`node:22-alpine`、`python:3.13-slim`），**版本真相**集中在 [`config/base_images.lock`](../../config/base_images.lock)（不可变 index digest）。本机 OrbStack 采用反向隔离（`orb config set network_proxy none`）：Docker daemon 没有代理路径，只有容器进程通过 `~/.docker/config.json` 的 `proxies.default` 走 `host.docker.internal:7890`。daemon 侧的 `FROM` 解析若本地未命中，必然直连 Docker Hub 超时——这不是代理故障，而是「基础镜像的获取」此前从未进入部署契约。

- 新机器首次部署前先执行 `scripts/pin_base_images.sh`：它用 `config/base_images.lock` 固定的校验和下载宿主侧 `skopeo`（不依赖任何预置镜像、不启动引导容器），经宿主代理按不可变 digest 把基础镜像直接导入本地 daemon。默认代理为 `http://127.0.0.1:7890`，可用 `KKMAIL_PIN_PROXY` 覆盖；设为空串表示宿主可直连 registry。这是全流程唯一联网点，幂等、可审计，且 daemon 始终不访问 registry。
- 工具版本、下载模板与各平台 SHA256 固定在 `config/base_images.lock` 的 `_tools` 段；镜像按目标 daemon 的 OS/架构选择（`--override-os/--override-arch`），信任策略固定为仓库内的 `config/containers/skopeo-policy.json`，完整性由 digest + 工具校验和保证。
- `scripts/deploy_mail_core.sh` 在 **push / 密封备份 / rollback tag 之前**断言这些 tag 在本地（`docker image inspect`），缺失即失败并提示运行引导脚本；`build` 不带 `--pull`，BuildKit 本地命中后零网络请求。
- 因此部署不再依赖「Docker Hub 当时是否可达」或「网关代理当时是否开启」；引导脚本自身也不再依赖 daemon 去拉取一个未固定的 `alpine:latest`（该设计此前在反向隔离环境下必然自举失败）。CBrowser 沙箱的直连隔离完全不受影响。
- 升级基础镜像：更新 lock 中的 digest，重新运行 `scripts/pin_base_images.sh`，再按常规流程部署。

## 部署备份与权限边界

- `scripts/deploy_mail_core.sh` 的备份服务以镜像内应用 UID 运行，blob 卷只读；密封包先写入容器私有目录，随后由宿主导出到本次部署新建的 `0700` staging 目录。导出后脚本会拒绝符号链接、规范文件/目录权限为 `0600`/`0700`、校验导出归属为执行部署的宿主用户，并用 `verify_backup_package` 校验通过后才原子发布为 `.scratch/deploy_backup_<stamp>`。

- 不要再用 `--user "$(id -u):$(id -g)"` 运行备份容器，也不要把宿主备份目录 bind mount 给备份进程；这样会让同一进程同时面对宿主与应用两个数据所有者。

- blob 与私有目录保持应用 UID + `0600`/`0700`。存量权限漂移时使用显式维护命令，不在应用启动时递归修补：

    ```bash
    docker compose -f docker-compose.mail-core.yml --profile distributed \
      run --rm --no-deps --entrypoint python3 api \
      -m mail_core.blobs.permissions /var/lib/kkmail/blobs
    ```

    宿主备份目录可用 `.venv/bin/python scripts/normalize_mail_core_permissions.py <dir>` 归一化。默认以应用 UID 运行只规范 mode，异属主会拒绝；需要修复 owner 时，以 root + `CHOWN/FOWNER/DAC_OVERRIDE` 显式提供目标 UID/GID：

    ```bash
    docker compose -f docker-compose.mail-core.yml --profile distributed \
      run --rm --no-deps --user 0:0 \
      --cap-add CHOWN --cap-add FOWNER --cap-add DAC_OVERRIDE \
      --entrypoint python3 api \
      -m mail_core.blobs.permissions /var/lib/kkmail/blobs \
      --target-uid 10001 --target-gid 999
    ```

    `DAC_OVERRIDE` 用于遍历异属主的 `0700` 目录，`FOWNER`/`CHOWN` 用于修改 mode/owner；这些能力只作用于一次性的维护容器，不加入长期运行服务。

## 对外暴露

Microsoft 网页 OAuth 需将 `MAIL_CORE_PUBLIC_ORIGIN` 设置为应用实际 HTTPS Origin（协议、域名及需要时的端口，不含路径或查询）。Compose 会将该值传入 API；修改后重新创建 API 容器。在 Entra 应用的 Web 平台登记 `<Origin>/api/accounts/oauth/callback/microsoft`，与账户表单显示的回调 URI 完全一致。Client ID 和 Client Secret 在账户表单输入，服务端加密保存，不写入镜像或前端包。Google 账户不使用 OAuth：仅通过 IMAP（`imap.gmail.com`）加应用专用密码接入，无需 Origin 或 Google Cloud 配置。

未设置 Origin 时，网页 Microsoft 浏览器登录入口显示配置提示，其他 IMAP（含 Google IMAP 应用专用密码）与设备码连接仍可使用。Electron 使用自身动态 loopback 回调和桌面客户端，不要求此公网配置。`MAIL_CORE_ALLOW_LOOPBACK_OAUTH_ORIGIN` 仅供明确受信的本机测试使用，生产网页不应开启。

不要把 8000 端口直接暴露到公网。需要远程访问时放在 TLS 反向代理之后，并：

- 无需为 Cookie 额外设置：经反向代理以 HTTPS 对外时，会话 Cookie 的 Secure 属性按请求 scheme 自动启用（须保证下方转发头信任配置正确，使应用看到的 scheme 为 https）；
- 让 uvicorn 信任代理的 `X-Forwarded-For`（uvicorn 不读取环境变量，需在启动命令中传递命令行参数 `--forwarded-allow-ips=<代理地址>`；在 Docker Compose 中可通过覆盖 `api` 服务的 `command` 传入此参数），使登录限速按真实客户端地址生效；
- 数据目录、PostgreSQL 数据与 blob 根目录放在加密卷上（Docker volume 本身不加密）。

## 不使用 Docker

API 服务默认同源托管 React 前端页面（在 `src/frontend/dist/`）。非 Docker 部署时必须先构建 SPA：

```bash
# 1. 构建前端 SPA 产物
cd src/frontend
npm ci
npm run build
cd ../..

# 2. 准备 Python 依赖并启动
pip install -r requirements-mail-core.txt
export MAIL_CORE_DATABASE_URL=postgresql+psycopg://<user>:<password>@127.0.0.1:5432/kkmail
export PYTHONPATH=src
python -m mail_core --data-dir /var/lib/kkmail    # 迁移 + API + 内嵌 worker
```

若拆分独立进程部署，API 与 Worker 必须共享相同的数据库连接、密钥配置与 blob 路径（Worker 独立进程不会自动解析 `--data-dir`，需通过环境变量提供所需密钥与路径）：

```bash
# API 进程（提供 HTTP 服务与静态 SPA）
PYTHONPATH=src python -m mail_core --data-dir /var/lib/kkmail --no-worker

# Worker 进程（后台执行拉信同步与任务）
export PYTHONPATH=src
# 方式 A：通过环境变量加载共享密钥与存储目录
export MAIL_CORE_DATABASE_URL=postgresql+psycopg://<user>:<password>@127.0.0.1:5432/kkmail
export MAIL_CORE_BLOB_KEY_V1="$(cat /var/lib/kkmail/secrets/blob-v1.key)"
export MAIL_CORE_BLOB_ROOT=/var/lib/kkmail/blobs
export MAIL_CORE_BACKUP_KEY="$(cat /var/lib/kkmail/secrets/backup.key)"
export MAIL_CORE_BACKUP_DIR=/var/lib/kkmail/backups
python -m mail_core.worker.main

# 方式 B：通过 bootstrap 共享加载同一数据目录并启动 worker
export MAIL_CORE_DATABASE_URL=postgresql+psycopg://<user>:<password>@127.0.0.1:5432/kkmail
python -c "from mail_core.runtime.bootstrap import bootstrap_data_dir; bootstrap_data_dir('/var/lib/kkmail'); from mail_core.worker.main import run; run()"
```

`--data-dir` 下会生成并持久化会话 / blob / 备份密钥（`secrets/`，0600），未配置登录密码时生成一次性 `initial-password.txt`；已在环境变量中提供的值优先。完整变量列表见 [src/mail_core/README.md](../../src/mail_core/README.md)。

## Microsoft 账户登录

设置页选择 Microsoft 后，可使用浏览器登录或设备码登录。两种方式都由应用自动取得 Refresh Token，账号门户只提供 Client ID 与需要时的 Secret value。

浏览器登录：网页部署复用 `MAIL_CORE_PUBLIC_ORIGIN`，在自有 Entra 应用登记 Web 回调 `<Origin>/api/accounts/oauth/callback/microsoft`，填写匹配的 Secret value。Electron 选择移动和桌面应用，登记表单显示的 localhost 回调路径；微软对 localhost 忽略动态端口，但路径仍须匹配，此规则不适用于 127.0.0.1。

设备码登录：在 Entra Authentication 启用 Allow public client flows，回到设置页选择设备码方式。复制短验证码，打开界面给出的微软官方验证页，输入代码并登录，返回 kkmail 等待授权确认，再点击添加或保存。无需公网回调、固定本地端口或 Secret。

应用账号类型及租户须包含目标个人或组织账号。添加 Graph 委托 Mail.ReadWrite 与 User.Read，持续后台访问由应用自动申请。应用注册需要可用 Entra 租户与注册权限，企业可能要求管理员同意；并非每个个人微软账号都能自行创建应用。新增/编辑的帮助弹窗提供完整步骤与官方链接。
