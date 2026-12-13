# Task review t0246（reviewer_focus: 通用）

- task：`t0246_container_pg_restore_coverage`
- spec：`docs/tasks/t0246_container_pg_restore_coverage/task.md`
- diff_anchor：`c912fbbdac7bae391a27ab0a364f84c053551511`
- target：`git diff c912fbbdac7bae391a27ab0a364f84c053551511`
- round：1
- reviewed_at：2026-12-13T10:09:28+08:00

reviewed_scope: f43c8cfdcf626f22

## Findings

### t0246_gen_f0001 - 表计数抽检对 folders/messages 为 0==0 空比较，数据保真信号弱

- 严重度：minor
- 锚点：AC-0001「`accounts`、`folders`、`messages` 表存在，且抽检行数与源库一致」——形式满足，但两张基线表两库计数均为 0
- 位置：`tests/mail_core/test_backup_container_permissions.py:495-499`
- 问题：种子数据只插入一条 `accounts`（`:387-400`），`folders`、`messages` 在源库均为 0 行；循环断言 `table_count(target, table) == table_count(source, table)`（`:495-498`）对这两张表退化成 `0 == 0`，即使恢复过程中这两张表的全部数据丢失也不会失败。当前用例只能证明这两张表在目标库被建出来，无法证明其数据被还原（即真实数据保真只覆盖 `accounts` 一行）。
- 建议：在备份前插入至少一条 `folders` 与一条 `messages`（沿 `accounts`→`folders`→`messages` 外键链），使两张表计数为非零值后再比较；或对非空表改成比较分类汇总值。属覆盖增强，不阻断。

### t0246_gen_f0002 - 未在恢复前留源库快照，「源库未被修改」只在恢复后比较

- 严重度：minor
- 锚点：spec 上下文区「测试策略：断言恢复后源库数据未被修改，目标库计数与源库一致」
- 位置：`tests/mail_core/test_backup_container_permissions.py:437-499`
- 问题：用例在恢复前没有记录源库计数或数据摘要，只在恢复后把目标库与「已被恢复操作触碰过」的源库做比较（`:495-498`）。若恢复过程对源库行了原地 UPDATE（计数不变、内容改变），或删除了某些行而目标库同时少行，比较仍可能相等，用例保持绿色；当前唯一兜底是最后一行 `accounts == "1"`（`:499`），只覆盖单一计数维度。上下文区已批准要求「断言源库未被修改」，该断言缺失。
- 建议：备份/恢复前用 `psql` 采集源库计数或 `checksum` 摘要，恢复后再采一次并断言前后一致（计数 + 关键表数据摘要）。

### t0246_gen_f0003 - 用例未显式指定或断言应用 uid，uid 约束依赖镜像默认 USER

- 严重度：minor
- 锚点：AC-0001「以应用 uid 在镜像内运行 `pg_restore`」
- 位置：`tests/mail_core/test_backup_container_permissions.py:464-480`
- 问题：恢复命令的 `docker run` 未传 `--user`，因此是否以 10001 运行完全取决于 `Dockerfile.mail-core` 的默认 `USER`。若镜像默认用户后续改成 root，本 AC 的「应用 uid」条件会失守而用例依然通过。同文件 `test_backup_container_reads_private_blobs_and_exports_host_owned_package:149-150` 有 `id -u == 10001` 断言，但那是另一条用例，不能覆盖本用例的执行身份。
- 建议：恢复与备份两个 `docker run` 显式加 `--user 10001:999`，或在用例内先跑 `id -u` 断言再执行恢复。

### t0246_gen_f0004 - 用例未断言输入包确为密封包（`backup.kkbak` / `encrypted`）

- 严重度：minor
- 锚点：AC-0001「可将密封备份包的 `postgres.dump` 成功恢复」
- 位置：`tests/mail_core/test_backup_container_permissions.py:426-435`
- 问题：新用例只做 `verify_backup_package(destination).ok`，未断言 `destination/backup.kkbak` 存在或外层 manifest `encrypted` 为真。若 `run_backup` 的密封路径因密钥处理回归而退化为明文包，`verify` 与 `restore` 仍会成功，用例变绿，但 AC 声称的「密封包」前提没有被本用例证明（同文件首条用例 `:203` 有该断言，可作部分兜底）。
- 建议：在本用例补 `assert (destination / "backup.kkbak").is_file()`，并断言外层 manifest `encrypted` 为 `true`。

### t0246_gen_f0005 - 新用例复制首条用例约 50 行 env/backup/export 样板

- 严重度：minor
- 锚点：可维护性（同形逻辑散落，非 AC 违规）
- 位置：`tests/mail_core/test_backup_container_permissions.py:357-435`
- 问题：环境变量拼装、`run_backup`、`export_container_package`、`staging`/`backup_dir` 准备与首条用例 `:153-201` 几乎逐行重复。两处并存后，`run_backup` 调用方式、env 键或导出流程一旦调整需同步修改两份，易出现行为分叉。
- 建议：抽成 fixture（如 `sealed_package` / `backup_env`）或在模块级 helper 统一生成 env_args 与导出包，供两条用例复用。

## 结论

- 前轮 finding 复核：Round 1，无前轮记录。
- 本轮新发现：5 条（均为 minor，无 blocking）。
- 未进表的提示：无；diff 仅新增 1 条 Docker 集成用例与 task/progress 文档更新，未触及 `src/mail_core/backup/` 生产逻辑、部署脚本或依赖，符合 spec 非范围约束；`test_backup_container_permissions.py` 增至 499 行仍在可接受规模。已实测复核 `scripts/run-mail-core-tests.sh run -k test_backup_container_permissions` 为 `3 passed`，新增用例真实执行未被 skip。
- 总体判断：AC-0001 的核心链路（镜像内 `pg_restore`、恢复到独立库 `kkmail_restore_verify`、四表计数比对、恢复退出码为 0、不依赖宿主 pg_restore）真实可验证，打勾成立；仅存在断言强度与可维护性层面的 minor 改进项，不阻断。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑 `scripts/run-mail-core-tests.sh run -k test_backup_container_permissions` 得 `3 passed`（新增用例实际执行），用例在 `Dockerfile.mail-core` 镜像内以默认应用 uid 调用生产 `restore_backup_package`（`shutil.which("pg_restore")` 在容器内解析）恢复到新建的 `kkmail_restore_verify`，断言进程退出码 0、`database_restored` 为真，并经 `psql` 比对 `accounts`/`folders`/`messages`/`account_aliases` 与源库计数一致、`accounts` 为 1。

coverage = 1 / 1

verdict: PASS

## Round 2 (2026-12-13T10:13:21+08:00)

reviewed_scope: c047d560b1922ee2

### 前轮 finding 复核

- `t0246_gen_f0001`（minor，folders/messages 计数 0==0 空比较）：**已消除**。种子数据同时写入 `accounts`、`folders`、`messages` 各 1 行（`tests/mail_core/test_backup_container_permissions.py:387-406`），并对 `source_counts["folders"]`、`source_counts["messages"]` 断言为 `"1"`（`:512-514`），目标库比较不再退化为 `0 == 0`。
- `t0246_gen_f0002`（minor，源库未被修改缺证据）：**修不彻底，仍为 minor**。`source_counts` 在恢复命令执行成功之后才采集（恢复 `:472-491`，快照 `:506-509`），并非「恢复前」快照；`:515-518` 复采源库计数也只是恢复后的第二次观测。计数维度已被硬编码期望值 `"1"` 盖住（`:512-514` + `:516-518`），但计数不变的原地 UPDATE（原 finding 明确列出的失败场景）依旧无法被用例发现。`progress.md:43` 自称「恢复前后分别取源库计数」，与代码实际取样时机不符。建议仍按原方向改为恢复前采集源库计数或摘要，恢复后再比对。
- `t0246_gen_f0003`（minor，uid 约束依赖镜像默认 USER）：**已消除**。恢复命令 `docker run` 显式传 `--user 10001:999`（`:472-488`），容器内打印 `os.getuid()` 并断言 `"uid": 10001`（`:468`、`:491`）；若执行身份漂移该断言立即失败。
- `t0246_gen_f0004`（minor，未断言密封包）：**已消除**。用例补 `assert (destination / "backup.kkbak").is_file()`（`:442`）；`run_backup` 默认 `encrypt=True` 且缺密钥直接报错（`src/mail_core/backup/package.py:970-972`），`export_container_package` 亦对缺失 `backup.kkbak` 抛错（`src/mail_core/backup/export.py:99-100`），密封前提已被证明。
- `t0246_gen_f0005`（minor，样板复制）：**同意撤回**。两用例共用同一 fixture 但各自线性可读；抽出共享 helper 属测试结构整理，不影响 AC 可验证性，撤回理由可接受。

### 本轮新发现

0 条。修复过程未引入新的正确性、安全、契约或测试可信问题：新增种子 SQL 三行在同一 `psql -c` 中执行（`:399-404`），任一句失败即非零退出并被 `_docker` 的 `check=True` 暴露，不存在静默部分写入；`--user 10001:999` 与容器内 `/backup`（0700、owner kkmail）权限相容，实测通过。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑 `scripts/run-mail-core-tests.sh run -k test_backup_container_permissions` 得 `3 passed`（新增用例真实执行未 skip）；用例在 `Dockerfile.mail-core` 镜像内以 `--user 10001:999` 调用生产 `restore_backup_package`（容器内解析 `pg_restore`）恢复到新建 `kkmail_restore_verify`，断言退出码 0、`database_restored` 为真、容器内 uid 为 10001，并比对 `accounts`/`folders`/`messages`/`account_aliases` 与源库计数一致且三者均为 1。

coverage = 1 / 1

verdict: PASS

## Round 3 (2026-12-13T10:15:50+08:00)

reviewed_scope: a2fea0135dd04f53

### 前轮 finding 复核

- `t0246_gen_f0001`（minor）：**已消除**（Round 2 已确认，本轮未回退）。种子三表各 1 行（`tests/mail_core/test_backup_container_permissions.py:387-406`），目标库计数与源库比较非零（`:517-518`）。
- `t0246_gen_f0002`（minor，源库未被修改缺证据）：**已消除**。`source_counts` 现于恢复命令之前采集（`:457-466`，早于 `:468-478` 建目标库与 `:496-512` 执行恢复），恢复后再 `:517-518` 把目标库计数与该恢复前快照比较，并在 `:520-522` 重新读取源库断言仍为 1，已覆盖原 finding 指出的「恢复后行被删除而目标库同时少行」场景。`progress.md:53` 的「快照移到恢复命令之前采集，恢复后再比对」与代码一致，Round 2 指出的表述不符已消除。
- `t0246_gen_f0003`（minor）：**已消除**（Round 2 已确认，本轮未回退）。`--user 10001:999`（`:496-500`）与容器内 `os.getuid()` 断言（`:492`、`:515`）。
- `t0246_gen_f0004`（minor）：**已消除**（Round 2 已确认，本轮未回退）。`backup.kkbak` 存在断言（`:442`）。
- `t0246_gen_f0005`（minor）：**撤回维持**。Round 2 已同意撤回，本轮无新证据要求恢复该建议。

### 本轮新发现

0 条。本轮改动仅把源库计数快照前移，并把硬编码期望值改为整字典断言（`:461-466`），未引入新的正确性、安全、契约或测试可信问题：快照与恢复之间唯一新增操作是 `CREATE DATABASE kkmail_restore_verify`（`:468-478`），不触碰源库；恢复后源库复采断言（`:520-522`）与目标库比较（`:517-518`）互相独立。

未进表的提示：源库快照仍只覆盖计数，计数不变的原地 UPDATE 理论上不可见；这已超出原 finding 的最小修复方向（计数或摘要）且不构成 AC 违规，作为可选加固，不再出 finding。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。重跑 `scripts/run-mail-core-tests.sh run -k test_backup_container_permissions` 得 `3 passed`（新增用例实际执行未 skip）；用例在 `Dockerfile.mail-core` 镜像内以 `--user 10001:999` 调用生产 `restore_backup_package`（容器内解析 `pg_restore`）恢复到新建 `kkmail_restore_verify`，断言退出码 0、`database_restored` 为真、容器内 uid 10001，并以恢复前源库快照比对 `accounts`/`folders`/`messages`/`account_aliases` 四表计数一致后复验源库未被改动。

coverage = 1 / 1

verdict: PASS
