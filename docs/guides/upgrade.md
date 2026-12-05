# 升级与备份

`mail-core` 部署的备份、升级与恢复操作说明。

## 一、 密封备份

不要对运行中的 PostgreSQL 数据目录直接执行裸 `cp`。所有升级或维护变更前必须先生成并校验加密密封备份包（需 `pg_dump` 可用，且 `MAIL_CORE_BACKUP_KEY` 与 Blob 密钥不同并已离线妥善保存）：

- **分布式 Docker Compose 栈**：运行仓库根目录 `scripts/deploy_mail_core.sh`，脚本自动拉起只读挂载 Blob 卷的 `backup` 容器（以应用 UID 读取 `0600` Blob），导出至宿主 `0700` staging 目录并通过 `verify_backup_package` 校验后原子发布至 `.scratch/deploy_backup_<stamp>`。
- **源码直跑或单次手工备份**（在仓库根目录执行，前置条件：已配置 `MAIL_CORE_DATABASE_URL`、`MAIL_CORE_BLOB_KEY_V1`、`MAIL_CORE_BLOB_ROOT`、`MAIL_CORE_BACKUP_KEY`，`pg_dump` 在 `PATH` 中）：
    ```bash
    PYTHONPATH=src .venv/bin/python -c "from mail_core.backup import run_backup; print(run_backup(output_dir='/path/to/backups'))"
    ```
    未显式传 `output_dir` 时读取 `MAIL_CORE_BACKUP_DIR`；返回 JSON 中 `"status": "ok"` 且 `verify.ok == True` 为成功判据。

## 二、 数据库基线与代码升级

1. **数据库迁移边界**：
    - `src/mail_core/db/alembic/versions/` 当前以单一统一基线 `20261204_0001`（`20261204_0001_clean_slate_baseline.py`）作为 schema 起点；启动入口（`python -m mail_core`、`--migrate-only`、`--check-migrations`）与离线工具 `scripts/migrate_to_unified_baseline.py` 共用 `mail_core.db.baseline.execute_migration` 执行器。
    - 执行器先以只读连接（`SET TRANSACTION READ ONLY`）完成版本分类与 `compare_metadata` 全量 30 张 ORM 表结构比对，释放只读连接后再执行写操作：空库由启动入口执行 `alembic upgrade head` 初始化；已处于 `20261204_0001` 的库校验零漂移并幂等清理废弃设置键；无 `alembic_version` 但存在业务表、多头版本、未知旧版本或 schema 漂移的数据库一律拒绝启动，防止破坏存量数据。
    - 离线校验或盖印工具（仅支持 PostgreSQL，在仓库根源码环境执行，宿主访问 Compose PostgreSQL 使用 `127.0.0.1:5433`）：
        ```bash
        export MAIL_CORE_DATABASE_URL='postgresql+psycopg://kkmail:<POSTGRES_PASSWORD>@127.0.0.1:5433/kkmail_mail'
        PYTHONPATH=src .venv/bin/python scripts/migrate_to_unified_baseline.py --dry-run
        PYTHONPATH=src .venv/bin/python scripts/migrate_to_unified_baseline.py
        ```
        退出码 `0` 表示校验/升级通过，`1` 表示 schema 校验不匹配，`2` 表示连接或配置错误（停止升级并按备份恢复流程处置）。
2. **常规服务升级步骤**：
    - **单机默认（嵌入式 Compose）**：在仓库根执行 `scripts/deploy_embedded.sh`（或 `docker compose -f docker-compose.embedded.yml up --build -d`），新镜像构建成功后重启单进程容器，进程自动完成迁移再对外提供服务。
    - **分布式扩展（独立 API/Worker Compose）**：在仓库根执行 `scripts/deploy_mail_core.sh`（或手动执行 `docker compose -f docker-compose.mail-core.yml --profile distributed up --build -d api worker`；必须携带 `--profile distributed`，否则不会运行 `migrate` 服务）。
    - **非 Docker 直跑**：拉取代码、执行 `.venv/bin/pip install -r requirements-mail-core.txt`、`(cd src/frontend && npm ci && npm run build)`，先运行 `PYTHONPATH=src .venv/bin/python -m mail_core --check-migrations` 或 `--migrate-only` 确认返回 `0`，再重启服务进程。
3. **升级后验证**：访问 `/ready` 返回 HTTP `200`（确认数据库连接、schema 与代码 head 一致且 LISTEN/Worker 就绪）。
4. **Gmail 历史 Important 标签回填（按需维护命令）**：对存量历史邮件需要补齐 `X-GM-LABELS` 投影至 `message_locations` 时，在升级完成后执行一次：
    ```bash
    # 单机嵌入式 Compose
    docker compose -f docker-compose.embedded.yml exec app \
      python -m mail_core --skip-migrations --backfill-gmail-labels

    # 分布式 Compose
    docker compose -f docker-compose.mail-core.yml --profile distributed \
      run --rm --no-deps --entrypoint python3 api \
      -m mail_core --skip-migrations --backfill-gmail-labels

    # 非 Docker 直跑
    PYTHONPATH=src .venv/bin/python -m mail_core --skip-migrations --backfill-gmail-labels
    ```
    该命令与常规同步通过账号租约互斥，不新增邮件、不改写同步 checkpoint；已完成当前回填版本的账号自动跳过，支持 `--account-id <UUID>` 限定单账号或 `--force` 幂等重跑。

## 三、 回滚、权限修复与密钥轮换退休

- **回滚与降级红线**：统一基线迁移 `20261204_0001` 的 `downgrade()` 会删除全部业务表，**严禁在生产环境执行 `alembic downgrade base`**。跨结构变更回滚必须停止新版本容器/进程，使用升级前生成的密封备份包执行恢复（演练与校验脚本见 `scripts/mail-core-backup-restore-drill.sh`），切回旧版镜像后确认 `/ready` 返回 `200`；备份快照之后产生的新写入不在恢复点内。
- **私有权限归一化**：Blob 文件固定为应用 UID + `0600`、私有目录 `0700`，恢复后不继承归档 UID 或进程 umask。存量权限漂移时在容器或宿主显式运行维护命令修复（具体命令见 [deployment.md](deployment.md)「部署备份与权限边界」），应用启动路径不做递归 `chmod`/`chown`。
- **Blob 密钥轮换退休条件**：轮换期间 `MAIL_CORE_BLOB_KEYS` 必须保留全部旧版本密钥。执行 `run_rewrap()` 后，仅当返回结果同时满足 `errors == []`、`remaining_old_version_blobs == 0`、`remaining_old_version_credentials == 0` 且 `safe_to_retire_old_keys == true` 时，才可从密钥环移除旧密钥；任一条件未满足时必须保留旧密钥并排查重跑。
