# Task spec

## 背景

- 来源：`t0242` Round-1 review finding `t0242_test_f0004`（minor）。
- 内容：`t0242` 已验证主镜像内 `pg_dump` 备份与宿主代理跨库恢复，但「主镜像内 `pg_restore` 完成跨库恢复」无直接用例。现有 `tests/mail_core/test_backup_container_permissions.py` 只覆盖应用 uid 读取私有 blobs、密封包导出与权限归一化，恢复路径依赖宿主侧客户端或其它用例。

本 task 补一次镜像内恢复的直接 Docker 集成验证，证明生产镜像自带的 `pg_restore` 能独立消费密封包中的数据库转储。

## 契约区

### 范围

- 在 `tests/mail_core/test_backup_container_permissions.py` 增补镜像内恢复用例：
    - 复用现有 `backup_image` / `docker_stack` fixture 与真实 PostgreSQL 16 容器；
    - 通过 `run_backup` 生成密封包后，在备份镜像内以应用 uid（10001:999）执行 `pg_restore`，将 `postgres.dump` 恢复到隔离目标库（不是源库 `kkmail_mail`）；
    - 目标库由测试在同一 PostgreSQL 实例内预建，名称独立且一次性；
    - 抽查 `accounts`、`folders`、`messages` 等基线表存在并比较源库/目标库行数；
    - 明确断言恢复进程退出码为 0。
- 测试不得依赖宿主 `pg_restore` 二进制存在。

### 非范围

- 不修改 `src/mail_core/backup/` 的备份/恢复生产逻辑或包格式。
- 不修改 `scripts/deploy_embedded.sh` 与部署流程。
- 不重复宿主代理跨库恢复测试（`t0242` 已覆盖）。
- 不新增第三方依赖或测试镜像层。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：在仅有主镜像 `Dockerfile.mail-core` 与真实 PostgreSQL 容器的环境中，以应用 uid 在镜像内运行 `pg_restore`，可将密封备份包的 `postgres.dump` 成功恢复到隔离目标库；恢复到源库之外的目标库后，`accounts`、`folders`、`messages` 表存在，且抽检行数与源库一致，恢复命令退出码为 0。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试：由 `tests/mail_core/test_backup_container_permissions.py` 的 Docker 集成用例验证（需要 Docker daemon，缺 Docker 时按既有 fixture 约定 skip）。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：`t0242` Round-1 review finding `t0242_test_f0004`

### 有意不测

- 不测宿主代理恢复、备份加密密钥轮换与 drill 剧本：分别由 `t0242` 既有用例与 drill 脚本覆盖。

### 测试策略

- 扩展 `test_backup_container_permissions.py`：在现有 `docker_stack` 中预建 `kkmail_restore_verify` 目标库，生成备份后进入备份镜像执行 `pg_restore --no-owner --no-privileges -d <target> /backup/postgres.dump`，再用镜像内 `psql` 或 Python 驱动比较表计数。
- 断言恢复后源库数据未被修改，目标库计数与源库一致。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。主镜像已包含 `pg_restore`，`postgres.dump` 成员与 PostgreSQL 16 版本均在当前代码与 Dockerfile 中核实。

### 风险与回退

- 风险：Docker 集成用例增加约一次镜像构建与备份/恢复耗时；仅在 PG 全量门禁中运行，不影响快速门禁。
- 回退：纯测试新增，删除用例即可回退，无生产代码变更。

### 依赖与约束

- 依赖：`t0242`（密封备份包与主镜像备份运行时）。
- 冲突：无。
- 约束：single review；不改生产逻辑、不引入新依赖。

### Finalization 时更新的 blueprint

- 无长期 spec 变更：`specs_index: not_applicable: 纯测试覆盖扩展，不改变对外契约`。
