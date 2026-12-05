# mail-core L2 集成测试夹具 (Fixtures)

|目录路径|职责说明|
|---|---|
|`dovecot/`|Alpine Dovecot 容器镜像 + 预置初始数据的 Maildir 目录（账号：`alice@kkmail.test` / 密码：`alice-imap-pass`）|
|`maildir/`|相同的邮箱目录布局，用作 pymap 内存回退|

## 启动与运行

日常完整验证优先通过仓库根目录统一门禁入口运行（自动拉起本 worktree 专用 PostgreSQL 与 Dovecot 容器并传递动态端口，需 Docker 可用且已配置 `KKMAIL_TEST_PG_PASSWORD`）：

```bash
scripts/run-mail-core-tests.sh run -k test_imap
```

若仅需在仓库根单独启动本 worktree 的 Dovecot 容器手工联调协议适配器（前置条件：Docker 可用、`.venv` 已安装 `requirements-dev.txt`）：

```bash
# 1. 启动本 worktree 的 Dovecot 服务并读取实际动态端口
./scripts/start-mail-core-imap.sh

# 2. 指定动态端口运行单文件协议测试（全部用例 passed 为通过）
export MAIL_CORE_IMAP_PORT=<脚本打印的动态端口>
PYTHONPATH=src .venv/bin/pytest tests/mail_core/test_imap_provider_live.py -q
```
