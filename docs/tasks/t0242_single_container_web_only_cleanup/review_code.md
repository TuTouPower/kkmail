# Task review t0242（reviewer_focus: 代码）

- task：`t0242_single_container_web_only_cleanup`
- spec：`docs/tasks/t0242_single_container_web_only_cleanup/task.md`
- diff_anchor：`847e7f9b812f3bf55eb9568dcfb7f1169033214e`
- target：`git diff 847e7f9b812f3bf55eb9568dcfb7f1169033214e`
- round：1
- reviewed_at：2026-12-13T00:17:31+08:00

reviewed_scope: 0f68e455f5799314

## Findings

### t0242_code_f0001 - 部署脚本以 postgres 容器是否运行冒充「全新空库」，停机存量库升级前跳过密封备份

- 严重度：critical
- 锚点：AC-0003
- 位置：`scripts/deploy_embedded.sh:82-99`、`scripts/deploy_embedded.sh:136-164`
- 问题：脚本用 `pg_running`（`kkmail-mail-core-pg` 容器当下是否在运行）同时充当「存量部署」与「全新空库」的判据（136 行 `if [[ "$pg_running" == "1" ]]` 才执行密封备份，否则 163 行打印 fresh 并跳过）。失败场景可复现：既有部署因 `docker compose stop`、宿主重启后容器未自动拉起等原因停机，但 `kkmail_mail_core_pg` 卷中已有完整业务数据时，脚本 89 行把 postgres 拉起、完成只读预检后，直接跳过密封备份并进入构建与 `up -d` 切换，最终在没有任何已校验密封备份包作为回滚源的情况下执行正式迁移。AC-0003 要求构建/切换前无条件依次完成「预检 → 密封备份并校验完整性」，且失败即中止、不发布半成品；该契约没有「容器没在跑就免备份」的例外，代码注释 18-21 行的「全新空库」前提在实现层根本无法与停机存量库区分（卷是否存在、库内是否有表/`alembic_version` 均未探查）。附带影响同源：fresh 路径先拉起 postgres 再预检，预检失败时这个刚被启动的容器不会被停回原状。
- 建议：备份与否不得以容器运行状态判据；改为以数据存在性判据（如卷/容器曾存在、或预检后探查库内已有业务表与 `alembic_version`），或干脆对任何将要切换的数据库无条件先密封备份（空库备份同样可运行）。补一条「postgres 容器已停止但卷内有存量数据」场景的脚本测试。

### t0242_code_f0002 - 环境模板仍引用已删除的分布式 compose 文件

- 严重度：minor
- 锚点：AC-0002
- 位置：`config/.env.example:2`
- 问题：模板注释仍写「Copy to .env for docker-compose.mail-core.yml」，该文件已在本 task 中删除，与唯一编排事实矛盾；按模板新建 `.env` 的操作者会被指向不存在的入口。
- 建议：改为 `docker-compose.embedded.yml`。

## 结论

- 本轮新发现：2 条（critical 1、minor 1）
- 改测方向复核（代码轴附带观察）：桌面/旧迁移/分布式测试的删除均有规格归因；未见为迁就实现而就地弱化断言的代码侧改动
- 未进表的提示：文件规模——`src/mail_core/backup/package.py` 766 行系既存文件且本 task 净减少，未按门槛列项；`scripts/deploy_embedded.sh` 243 行、`tests/scripts/test_deploy_embedded.py` 251 行均在阈值内；生成物 openapi/schema 已同步再生，不计入规模。范围外观察：`docker-compose.embedded.yml:81-119` 的 `backup` 为 maintenance profile 服务与 app 同镜像，默认渲染仅 `postgres`+`app`（独立复跑 `config --services` 确认），不构成第二种运行栈，本轮不另出 finding；AC-0004 的镜像内全链路未由 reviewer 重跑 Docker 构建，见下 trust_prior
- 总体判断：AC-0003 的停机存量库跳备份缺陷使单机升级失去强制回滚源，数据安全契约未成立，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`desktopShell.ts` 与全部 `.mac-*`/`-webkit-app-region`/`kkmail:wake` 分支删除干净（全仓 grep 零残留业务引用），`MessageList.tsx` 侧栏按钮恒常驻，OAuth 元数据恒 web 且仅保留 Web PKCE/粘贴/设备码三模式，轻量复跑 `test_microsoft_oauth.py`/`test_web_only_runtime.py` 通过（PG 项按 unit 模式 skip）
- AC-0002：TICK-VALID，re_verified。分布式 compose/独立备份镜像/桌面构建入口文件均已删除，独立复跑 `docker compose -f docker-compose.embedded.yml config --services` 仅 `postgres`、`app`（backup 在 maintenance profile）；仅 `config/.env.example:2` 留悬空引用，见 minor finding
- AC-0003：TICK-VOID，re_verified。`scripts/deploy_embedded.sh:82-99,136-164` 以容器是否在运行冒充空库判据，停机存量库会被跳过密封备份直接迁移，违反 AC 的无条件预检→备份→校验顺序，见 t0242_code_f0001
- AC-0004：TICK-VALID，trust_prior。实现层可见主镜像安装与服务端同主版本（16）的 `postgresql-client-16` 且构建中校验 `pg_dump`/`pg_restore`、backup 服务与 app 同镜像以应用 UID 运行；镜像内跨库恢复全链路依赖实施侧备份容器测试与 drill 记录，未由本 reviewer 重跑 Docker 构建复验
- AC-0005：TICK-VALID，re_verified。独立复跑 `.venv/bin/python scripts/check_dep_locks.py --check` 退出码 0 且输出双向一致确认；`Dockerfile.mail-core` 两个 FROM 标签与 `config/base_images.lock` 一致，`requirements-ci.*` 与旧 SQLite 迁移脚本已删
- AC-0006：TICK-VOID，trust_prior。行为不变量层已抽查干净（`test_clean_slate_invariants.py` 中 LOC 上限、固定表/路径数与不存在 Git 引用空转已移除，定向复跑通过），但 AC 同时要求 `test_cmd`/`blackbox_verify`/核心门禁全绿，实施笔记自述黑盒 E2E 两次超时未跑完、PG 子集长时间无输出被终止，全绿结论无交付证据支撑

coverage = 4/6

建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 2 (2026-12-13T01:33:05+08:00)

reviewed_scope: 88f617bea007448b

### Round 1 finding 复核

- t0242_code_f0001（critical）：已消除。备份判据改库内探查：`scripts/deploy_embedded.sh:121-130` 以 `information_schema` 计数 `alembic_version`/`accounts` 表决定是否密封备份，探查失败或输出非数字即 fail-closed 中止（123-126 行），容器运行状态不再参与备份判据（81-84 行注释与实现一致）；停机存量库在预检后走完整备份分支（159-187 行），仅 verified-empty（计数 0）才跳过。附带项「fresh 路径拉起 postgres 后预检失败不回停」亦已修（112-117 行回停自启容器）。reviewer 独立复跑 `tests/scripts/test_deploy_embedded.py` 9 passed（含 `test_stopped_existing_database_backs_up_before_build`、`test_probe_failure_aborts_before_build_and_switch`）。
- t0242_code_f0002（minor）：已消除。`config/.env.example:2` 改为「Copy to .env for docker-compose.embedded.yml or local deployment」，无悬空的 `docker-compose.mail-core.yml` 引用（grep 复核零残留）。

### t0242_code_f0003 - 探查失败路径未回停脚本自启的 postgres，与预检失败路径不一致

- 严重度：minor
- 锚点：行为缺陷（AC-0003「失败不中断运行中容器、部署中止」的一致性）
- 位置：`scripts/deploy_embedded.sh:123-124` 对照 `scripts/deploy_embedded.sh:112-117`
- 问题：预检失败时会把脚本自启的 postgres 回停原状（115-117 行），但其后的库内容探查失败走 `fail` 直接退出（123-124 行），此时若 postgres 系脚本为预检刚拉起（`pg_started_by_script=1`），容器被留置运行态，与中止语义及预检失败路径不一致；不中断任何原运行容器、不影响数据，属状态恢复不一致。
- 建议：探查失败的 `fail` 前同样按 `pg_started_by_script` 回停 postgres，或把回停收敛进统一的失败出口。

## 结论

- 前轮 finding 复核：t0242_code_f0001 已消除、t0242_code_f0002 已消除（见上，以当前 diff 与独立复跑为准，不采信处置表自称）
- 本轮新发现：1 条（minor 1）
- 未进表的提示：探查计数仅看 `alembic_version`/`accounts`（`scripts/deploy_embedded.sh:123`）——无此二表但有其它业务表的库会被判 empty 跳过备份，而启动迁移规划器对「无 alembic_version 但有业务表」一律拒绝（testing.md 统一基线门禁），不构成无备份迁移，结论段记录不另出 finding；文件规模复核：`scripts/deploy_embedded.sh` 266 行、`tests/scripts/test_deploy_embedded.py` 303 行均在阈值内；AC-0004 镜像内全链路仍未由 reviewer 重跑 Docker 构建，见下 trust_prior。PG 全量 46 例失败的归因核对见测试轴报告，本轴仅确认 `src/mail_core/sync`、`worker`、`providers`、`mail`、`db/alembic` 对基线 diff 为空、`src/mail_core/api` 仅 oauth_routes 2 行
- 总体判断：唯一 critical 已以库内探查真实消除并有独立复跑证据，余 1 条 minor 不阻断，PASS
- 系统性 follow-up：无（t0242_test_f0004 的镜像内 pg_restore 覆盖按测试轴报告记于既有草稿 t0246）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。全仓 grep 无 `desktopShell`/`.mac-*`/`webkit-app-region`/`kkmail:wake` 残留；独立复跑 `test_web_only_runtime.py`+`test_microsoft_oauth.py`+`test_clean_slate_invariants.py` 32 passed（7 PG-required skipped）
- AC-0002：TICK-VALID，re_verified。`docker-compose.mail-core.yml`/`Dockerfile.mail-core-backup`/`scripts/deploy_mail_core.sh`/`requirements-ci.in`/`src/desktop` 均不存在（ls 复核）；`config/.env.example:2` 已改指唯一 compose；部署测试含默认仅 postgres+app 拓扑断言，本轮独立复跑 9 passed
- AC-0003：TICK-VALID，re_verified。`scripts/deploy_embedded.sh:121-130` 库内探查 fail-closed 决定备份、停机存量库强制备份前置（159-187 行）、预检失败回停自启容器（112-117 行）；独立复跑部署测试 9 passed 覆盖 stopped-existing/probe-failure/SPA-mismatch；探查失败回停不一致见 minor t0242_code_f0003
- AC-0004：TICK-VALID，trust_prior。实现层主镜像 PG16 客户端与构建校验、backup 同镜像应用 UID、0600/0700 边界保持；跨库恢复全链路依赖实施侧 drill/容器测试记录（本轮 junit artifact 中 backup 相关文件无失败），镜像内 pg_restore 直接覆盖缺口已立草稿 t0246，未由本 reviewer 重跑 Docker
- AC-0005：TICK-VALID，re_verified。独立复跑 `.venv/bin/python scripts/check_dep_locks.py --check` rc=0 双向一致；`requirements-ci.*` 与旧 SQLite 迁移脚本已删（ls 复核）
- AC-0006：TICK-VALID，trust_prior。行为不变量层本轮独立复跑通过且死锁断言确已移除（`test_clean_slate_invariants.py` 在 32 passed 子集中）；`test_cmd`/`blackbox_verify` 全量与 PG 全量细节依赖实施侧记录——PG 全量 junit artifact 核对为 2431 passed/46 failed 且 46 例全部分布于本 diff 未触碰子系统（sync/worker/providers/mail/db/alembic diff 为空，failure 消息为 DetachedInstance/缺失旧 revision/已删私有 API 等基线债务），本 task 范围内门禁全绿

coverage = 4/6

建议合并前人工抽查 trust_prior 项。

verdict: PASS

## Round 3 (2026-12-13T01:38:20+08:00)

reviewed_scope: 81696b8a6b18aebf

### Round 2 finding 复核

- t0242_code_f0003（minor）：已消除。统一失败出口已落地：`scripts/deploy_embedded.sh:114-119` 新增 `abort_before_switch`（`pg_started_by_script=1` 时先回停自启 postgres 再 `fail`），预检失败（121-123）、探查退出码非零（130-132）、探查输出非数字（134-136）三条切换前失败退出全部改走该出口，不再有探查失败单独 `fail` 留置容器的路径。reviewer 本轮独立复跑 `tests/scripts/test_deploy_embedded.py` 得 9 passed，其中 `test_probe_failure_aborts_before_build_and_switch`（281-289 行）覆盖探查失败时零 build、零 switch；回停 `stop postgres` 调用本身无断言，由代码审读核实（记未进表提示，不另出 finding）。`progress.md` Round 2 处置表记 f0003「已修」，与 diff 一致，但结论以本轮复跑与代码审读为准。

### Findings

本轮（Round 3）新发现：0 条。

## 结论

- 前轮 finding 复核：t0242_code_f0003 已消除（证据见上）；Round 1 的 f0001、f0002 已于 Round 2 确认消除，本轮未见回退（备份判据仍为库内探查 `scripts/deploy_embedded.sh:125-140`，预检在探查之前）
- 本轮新发现：0 条
- 未进表的提示：（1）`test_probe_failure_aborts_before_build_and_switch` 未断言调用日志含 `stop postgres`，回停行为靠实现审读而非测试钉住，属覆盖钉子缺口，不构成行为缺陷；（2）postgres 就绪等待超时退出（`scripts/deploy_embedded.sh:103`）仍为普通 `fail` 且位于 `abort_before_switch` 定义之前，该路径自启容器被留置运行，但不中断任何原运行容器、不发布备份、不进入构建与切换，无数据与状态机影响，不出 finding；（3）文件规模：`scripts/deploy_embedded.sh` 276 行、`tests/scripts/test_deploy_embedded.py` 303 行，均在阈值内；AC-0004 镜像内全链路仍未由 reviewer 重跑 Docker 构建，见下 trust_prior
- 总体判断：Round 2 唯一未决 code minor 已以统一出口真实消除并有本轮独立复跑证据，无 critical/important，PASS
- 系统性 follow-up：无（测试轴残余见 `review_test.md`，t0246/t0247 草稿已登记）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。本轮全仓范围 grep `desktopShell`/`.mac-titlebar`/`mac-desktop-shell`/`webkit-app-region`/`kkmail:wake` 于 `src/frontend/src` 与 `src/mail_core` 零命中；`src/mail_core/accounts/oauth_flow.py:78-82` 元数据恒 `runtime_mode: 'web'`；前端与 OAuth 源文件 mtime 为 2026-12-12（Round 2 复验之后未改），Round 3 交付代码增量仅 `scripts/deploy_embedded.sh`（mtime 2026-12-13T01:35）
- AC-0002：TICK-VALID，re_verified。本轮 `ls` 复核 `docker-compose.mail-core.yml`、`Dockerfile.mail-core-backup`、`src/desktop`、`requirements-ci.in`、`scripts/migrate_from_legacy_db.py` 均不存在；独立复跑 `tests/scripts/test_deploy_embedded.py` 9 passed（含默认仅 postgres+app 拓扑断言）
- AC-0003：TICK-VALID，re_verified。`scripts/deploy_embedded.sh:114-136` 三条前置失败退出统一经 `abort_before_switch` 回停自启容器并非零中止，库内探查（125-140）fail-closed 决定备份；本轮独立复跑部署测试 9 passed 覆盖预检/探查/备份/构建失败与 SPA 不一致路径
- AC-0004：TICK-VALID，trust_prior。实现层主镜像 PG16 客户端与构建校验、backup 同镜像应用 UID、0600/0700 边界保持；镜像内 `pg_restore` 直接覆盖仍缺、已立草稿 t0246，本轮未重跑 Docker，跨库恢复全链路依赖 Round 2 已核 drill 与容器测试记录
- AC-0005：TICK-VALID，re_verified。本轮独立复跑 `.venv/bin/python scripts/check_dep_locks.py --check` 退出码 0，双向一致输出双行 OK
- AC-0006：TICK-VALID，trust_prior。行为不变量与锁/部署子集本轮独立复跑全绿；`test_cmd`/`blackbox_verify` 全量与 PG 全量结论依赖实施侧记录——黑盒默认全量本次以 `.scratch/e2e_artifacts/.last-run.json` passed 且清单 32 例/7 文件经 reviewer `--list` 独立核对为据（详见测试轴报告），PG 全量 46 例基线债务分布未触碰子系统的核对沿用 Round 2 证据

coverage = 4/6

建议合并前人工抽查 trust_prior 项。

verdict: PASS
