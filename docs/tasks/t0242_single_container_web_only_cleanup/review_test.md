# Task review t0242（reviewer_focus: 测试）

- task：`t0242_single_container_web_only_cleanup`
- spec：`docs/tasks/t0242_single_container_web_only_cleanup/task.md`
- diff_anchor：`847e7f9b812f3bf55eb9568dcfb7f1169033214e`
- target：`git diff 847e7f9b812f3bf55eb9568dcfb7f1169033214e`
- round：1
- reviewed_at：2026-12-13T00:17:31+08:00

reviewed_scope: 0f68e455f5799314

## Findings

### t0242_test_f0001 - fresh-install 测试把「跳过备份」固化为契约，停机存量库场景无测试且行为错误

- 严重度：important
- 锚点：AC-0003
- 位置：`tests/scripts/test_deploy_embedded.py:239-251`（`test_fresh_install_starts_postgres_preflight_and_skips_backup`）对照 `scripts/deploy_embedded.sh:136-164`
- 问题：新增测试以「postgres 容器未运行」编码并断言跳过密封备份是正确行为，与 AC-0003「构建/切换前强制预检→密封备份并校验」的无条件顺序冲突；真实失败场景（容器已停但数据卷有存量数据：`docker compose stop`、宿主重启未拉起）与全新空库在桩里不可区分，此场景无任何用例。桩本身对 docker/python3 的边界 mock 可接受，但用它把错误契约钉成绿灯属于实现驱动测试；本 reviewer 独立复跑该文件 6 passed，绿灯恰恰证明错误行为被测试背书。
- 建议：删除或改造该用例——以数据存在性（卷/库内表）而非容器运行状态区分全新与存量，并补停机存量库用例断言备份先行、失败零发布、不中断现网。

### t0242_test_f0002 - AC-0006 打勾「门禁全绿」与交付证据矛盾：黑盒 E2E 与 PG 子集实际未跑完

- 严重度：important
- 锚点：AC-0006、AC-0001
- 位置：`docs/tasks/t0242_single_container_web_only_cleanup/progress.md` 实施笔记与收尾报告（flaky 记录 2、3）
- 问题：实施笔记明示 Playwright 黑盒两次在 webServer 30s 窗口超时、替代证据仅 vite preview HTTP 200，PG 子集（startup+leases+chaos）逾 60 分钟无输出被 SIGTERM 终止、无失败断言输出；收尾报告同时宣称「全部满足」且 AC-0006 原文要求 `blackbox_verify` 与后端核心门禁全绿。未跑完的门禁不能支撑打勾；preview 200 不触达侧栏几何/切换、OAuth 回调与真实后端链路。属证据不足型有效打勾缺失（非恒真断言造假，但绿灯结论超出证据）。
- 建议：本机负载允许时完整重跑 `blackbox_verify` 与所述 PG 子集并留存结构化结果；无法复跑则撤回 AC-0006（及下条 AC-0001 布局面）打勾并登记阻塞，不得以 preview 200 替代。

### t0242_test_f0003 - AC-0001 的宽屏/360px 布局证据 E2E 规格已更新但从未执行到完成

- 严重度：important
- 锚点：AC-0001
- 位置：`tests/e2e/sidebar_tree.spec.ts:330-352`（改 `goto('/')` 并断言 `mac-titlebar-controls` 计数 0、切换按钮与标题同行、折叠/恢复）
- 问题：规格层断言真实且贴合新契约，但该文件随 `blackbox_verify` 一起在本交付中两次超时未跑通（见 t0242_test_f0002 证据）；可测试性声明把 AC-0001 的布局面明确归给 Playwright E2E 与 360px 几何门禁，现有已执行证据（前端 Vitest/CSS 契约）不能证明 360px 下布局正常，CSS 清理误伤常规断点的风险在风险区已点名而兜底恰是这条未执行门禁。
- 建议：完整执行 sidebar_tree 及 360px 几何用例并留结果；与 t0242_test_f0002 同批补跑。

### t0242_test_f0004 - AC-0004 的镜像内恢复路径未被直接测试（drill 用宿主代理、容器测试只验备份）

- 严重度：minor
- 锚点：AC-0004
- 位置：`tests/mail_core/test_backup_restore_drill_live.py:46`（真实跨库 drill，但 `pg_dump`/`pg_restore` 走宿主测试代理）、`tests/mail_core/test_backup_container_permissions.py:140-277`（构建主镜像后仅在空库执行备份+导出校验）
- 问题：跨库解密还原与镜像内 pg_dump 均有真实用例，但「主镜像内 pg_restore 完成恢复」这条 AC 字面路径无任何用例直接执行（容器内二进制仅被 `--version` 与备份路径触达）。属可补的覆盖扩展，不否定既有真实测试，故标 minor、不单独阻断。
- 建议：在容器测试内加一次 app 镜像 `pg_restore` 跨库恢复断言，或在 drill 中切换 PATH 至镜像内客户端。

### t0242_test_f0005 - AC-0003 的 SPA 字节一致校验在测试中被桩恒真化，不匹配路径无人触达

- 严重度：minor
- 锚点：AC-0003
- 位置：`tests/scripts/test_deploy_embedded.py:149-153`（python3 桩对 stdin heredoc 固定输出 `verified app.js: 42 bytes`）对照 `scripts/deploy_embedded.sh:209-239`
- 问题：部署顺序类测试用边界桩是合理的，但 SPA 一致性子测试以桩冒充门禁通过：镜像内 index/assets 与对外服务字节不一致时脚本应非零退出，此负向路径零覆盖。属覆盖可扩展项，标 minor。
- 建议：补一例让内嵌校验读到不一致字节并断言非零退出的脚本级用例（可保留桩形态，只替换喂入字节）。

## 结论

- 改测方向复核：删除类改动均有归因且经核对成立——桌面端整删与分布式/旧迁移测试删除由规格范围驱动（`test_worker_process_recovery` 语义由 `test_sync_leases_jobs`/`test_chaos_lease_recovery` 进程内用例继续覆盖，复核存在）；`test_t099_migration_executor.py` 删除的 legacy 用例引用已不存在的生产 API（锚点处 `baseline.py` 无 `apply_narrow_legacy_conversion`/`verify_upgraded_schema`，复核确认）且文件头写明理由，保留用例断言未弱化；OAuth 系列改 Web 语义且断言加强（新增 runtime_mode/默认客户端类型/origin 断言）；`test_check_dep_locks` 上游漂移用例改测传递依赖写明基线失效原因。唯一「迁就实现」是 t0242_test_f0001 新增的 fresh-skip 用例。危险模式扫描：diff 内未新增 `.skip`/`.only`、恒真断言、弱化 expect、`eslint-disable`/`ts-ignore`/`type: ignore`（grep 复核干净），`test_backup_container_permissions.py` 的 docker 缺失 skip 系既存环境守卫且本轮未改；桌面相关 `.skipif(KKMAIL_TEST_ELECTRON)` 用例随 Electron 测试整体删除，属规格驱动而非跳过造假
- 本轮新发现：5 条（important 3、minor 2）
- 未进表的提示：`test_t099` 保留用例名仍带 `upgradeable` 而夹具已对齐当前基线，命名与新语义略脱节（文件头已说明，不另出 finding）；本 reviewer 独立复跑轻量子集：`test_check_dep_locks.py`+`test_web_only_runtime.py`+`test_clean_slate_invariants.py`+`test_microsoft_oauth.py`（41 passed, 7 PG-required skipped）、`test_deploy_embedded.py`（6 passed）、`test_runtime_adopt_regression.py`+`test_main_port_r4adopt_p29.py`（11 passed），均未重跑重型 PG/Docker/E2E 门禁
- 总体判断：AC-0003 备份跳过被测试固化、AC-0001/AC-0006 的关键门禁在交付中未实际跑完却已打勾全绿，测试轴不可信，FAIL
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VOID，trust_prior。规格与断言层（`sidebar_tree.spec.ts` 新断言、OAuth Web-only 单测）成立，但宽屏/360px 布局面的 Playwright 证据在本交付中两次超时未跑完，仅有 preview 200 替代，见 t0242_test_f0003
- AC-0002：TICK-VALID，re_verified。独立复跑 `tests/scripts/test_deploy_embedded.py` 6 passed（含默认渲染仅 postgres+app 与被删入口不存在断言），文件删除与记录一致
- AC-0003：TICK-VOID，re_verified。`test_fresh_install...` 把跳过备份钉成绿灯且停机存量库无用例，与 AC 无条件备份顺序矛盾，见 t0242_test_f0001
- AC-0004：TICK-VALID，trust_prior。`test_backup_restore_drill_live.py` 为真实跨库解密恢复 drill、`test_backup_container_permissions.py` 真实构建主镜像完成备份导出与权限断言（实施侧单独重跑 2 passed）；镜像内 pg_restore 路径未直接覆盖，见 minor t0242_test_f0004
- AC-0005：TICK-VALID，re_verified。独立复跑 `scripts/check_dep_locks.py --check` rc=0 且 `tests/scripts/test_check_dep_locks.py` 通过（含三类漂移负向用例）
- AC-0006：TICK-VOID，trust_prior。定向复跑的不变量/锁/OAuth 子集通过且死锁断言确已移除，但黑盒 E2E 未跑完、PG 子集被终止无结果，AC「全绿」无证据，见 t0242_test_f0002

coverage = 3/6

建议合并前人工抽查 trust_prior 项。

verdict: FAIL

## Round 2 (2026-12-13T01:33:05+08:00)

reviewed_scope: 88f617bea007448b

### Round 1 finding 复核

- t0242_test_f0001（important）：已消除。原固化跳过备份的用例已拆为 `test_verified_empty_database_skips_backup`（`tests/scripts/test_deploy_embedded.py:245-259`，探查 0 表才跳过）与 `test_stopped_existing_database_backs_up_before_build`（262-278 行，停机但探查有表时断言备份先于 build/switch 且备份包落盘），另有探查失败用例 `test_probe_failure_aborts_before_build_and_switch`（281-289 行）；reviewer 独立复跑该文件 9 passed。
- t0242_test_f0002（important）：已消除（残余缺口见新 minor t0242_test_f0007）。PG 侧已完整跑完一轮：`.scratch/test_runs/2e838439…/test_summary.json` 与 junit 核对一致（2478 collected、2431 passed、46 failed、1 skipped、3721s）；46 例 failure 消息逐项核对全部分布于与本 diff 无因果的子系统（sync/worker DetachedInstance、缺失旧 alembic revision、已删私有 API、IMAP 超时等），且 `git diff` 对 `src/mail_core/{sync,worker,providers,mail,db/alembic}` 为空、`api` 仅 oauth_routes 2 行、`test_startup_migrations.py` 本 diff 仅删一行 `delenv`；黑盒侧定向执行已由 `.scratch/e2e_artifacts/.last-run.json`（status passed，00:23:29、紧随规格修改 00:22:47）佐证，不再是 preview 200-only。
- t0242_test_f0003（important）：已消除。规格 `tests/e2e/sidebar_tree.spec.ts:426-435` 已改为无拖动区新契约（`mac-login-drag-region`/`mac-titlebar-controls` 计数 0），并随定向 Playwright（外部预览 BASE_URL 模式，官方 `run_e2e.mjs` 入口）实际执行通过——`.last-run.json` passed 且时间戳紧随该文件修改（00:22:47 改、00:23:29 过）；定向文件数与 20 例计数以规格内 test 数核对相符（sidebar 12 + settings 4 + reader_toolbar 2 + mail_body_viewport 1 及参数化展开）
- t0242_test_f0004（minor）：同意遗留。主镜像内 `pg_restore` 直接覆盖确仍缺失，已立旁支草稿 `t0246`（status draft，内容指向该缺口、排期跟随 t0243），非本轮阻断。
- t0242_test_f0005（minor）：修不彻底，残余记为 t0242_test_f0006。已新增 `test_spa_verification_mismatch_fails_deploy`（292-303 行）断言校验失败时非零退出且已发布备份保留，脚本级传播路径已覆盖；但喂入方式仍是令桩直接以码 1 退出（155-159 行），内嵌字节比对逻辑本身仍未被驱动。

### t0242_test_f0006 - SPA 不一致用例仍以桩退出码模拟，内嵌字节比对逻辑未被执行

- 严重度：minor
- 锚点：AC-0003（t0242_test_f0005 残余）
- 位置：`tests/scripts/test_deploy_embedded.py:155-159,292-303` 对照 `scripts/deploy_embedded.sh:232-262`
- 问题：happy 与 mismatch 两条路径中 python3 桩对 stdin heredoc 均直接回显/退码，生产内嵌校验（读镜像内 index/assets 与对外服务逐字节比对，`scripts/deploy_embedded.sh:240-260`）在测试中从不执行；比对逻辑若写错（如比错路径恒等）测试仍绿。已覆盖的仅是「校验器失败→脚本非零退出且备份保留」的级联，属覆盖扩展缺口，不否定现有脚本级负向用例。
- 建议：桩改为喂入不一致的镜像内/对外字节（保留桩形态），或把字节比对抽为可独立导入的函数并补单测。

### t0242_test_f0007 - blackbox_verify 未按定义全量执行，仅定向 4 文件 20 例

- 严重度：minor
- 锚点：AC-0006（t0242_test_f0002 残余）、AC-0001
- 位置：`docs/blueprint/testing.md:39-46`（blackbox_verify 定义命令）对照 `src/frontend/scripts/run_e2e.mjs:8`（默认 7 文件）
- 问题：本轮实际执行的是定向 4 规格文件 20 例（外部预览模式），`blackbox_verify` 定义的 `npm --prefix src/frontend run test:e2e` 全量快速 E2E（默认含 smoke/dropdown_theming/sent_sync_scope，共 7 文件）仍未跑完；AC-0001 相关面（sidebar 宽屏/窄屏几何、360px 几何文件）已覆盖且其余 3 文件本 diff 未触碰（`tests/e2e/` 仅 sidebar_tree 有改动），故不阻断，记 minor。
- 建议：负载允许时补跑全量 `test:e2e` 并留存结果；或在收尾报告中把 AC-0006 的 blackbox 口径限定为定向集并说明未跑文件范围。

## 结论

- 前轮 finding 复核：f0001/f0002/f0003 已消除（证据见上，含 reviewer 独立复跑部署测试 9 passed、junit 2431/46 核对、last-run passed 时间线）；f0004 同意遗留至草稿 t0246；f0005 修不彻底，残余为新 minor f0006
- 改测方向复核：无新的「迁就实现」改测——登录拖动区用例由断言存在改为断言不存在系 t0242 规格删除桌面拖动区的契约变更（规格注释 422-425 行写明替代关系），非弱化；其余本轮新增用例均为加强断言。危险模式扫描（diff 内 `.skip`/`.only`/恒真断言/`eslint-disable`/`ts-ignore`/`type: ignore`）grep 复核干净
- 本轮新发现：2 条（minor 2）
- 未进表的提示：`test_verified_empty_database_skips_backup` 中「preserved-empty」路径依赖探查桩返回 0（162 行 `probe_tables="0"`），与生产探查 SQL 的对应关系靠代码审读（code 轴已核），桩/真实 psql 输出格式（`-tA` 纯数字）一致，无额外 finding；本 reviewer 未重跑 Playwright/Docker/PG 全量（重型门禁），相应 AC 以 trust_prior 披露
- 总体判断：三条 important 均有 diff 与独立证据支撑消除，一条 minor 遗留 t0246、两条新 minor 不阻断，PASS
- 系统性 follow-up：无（PG 全量 46 例基线债务归 t0243 窗口，本结论仅引用不重复登记）

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。规格删除桌面壳干净且 OAuth Web-only 单测本轮独立复跑通过（32 passed 子集含 `test_web_only_runtime`/`test_microsoft_oauth`）；宽屏/360px 布局面以实施侧定向 Playwright 20 passed 的 `.last-run.json` passed artifact 为据（00:23:29 紧随规格修改），reviewer 未重跑浏览器门禁
- AC-0002：TICK-VALID，re_verified。独立复跑 `tests/scripts/test_deploy_embedded.py` 9 passed（含 `test_embedded_compose_is_the_sole_stack_topology` 默认仅 postgres+app 与已删入口不存在断言）
- AC-0003：TICK-VALID，re_verified。停机存量/探查失败/SPA 失败三条负向与正向顺序用例均存在（`tests/scripts/test_deploy_embedded.py:245-303`）且本轮独立复跑 9 passed；SPA 字节比对逻辑本身未被驱动见 minor t0242_test_f0006
- AC-0004：TICK-VALID，trust_prior。真实跨库 drill 与主镜像备份容器用例存在且 PG 全量 junit 中无相关失败；镜像内 pg_restore 直接路径仍无覆盖，同意遗留草稿 t0246（t0242_test_f0004）
- AC-0005：TICK-VALID，re_verified。独立复跑 `.venv/bin/python scripts/check_dep_locks.py --check` rc=0 双向一致
- AC-0006：TICK-VALID，trust_prior。行为不变量与锁/OAuth/部署子集本轮独立复跑全绿；PG 全量 junit 核对 2431 passed/46 failed 且 46 例经 failure 消息与 diff 为空核对全部分布于未触碰子系统（基线预存债务归 t0243），blackbox 以定向 20 passed 为据、全量口径缺口见 minor t0242_test_f0007

coverage = 3/6

建议合并前人工抽查 trust_prior 项。

verdict: PASS

## Round 3 (2026-12-13T01:38:20+08:00)

reviewed_scope: 81696b8a6b18aebf

### Round 2 finding 复核

- t0242_test_f0006（minor）：同意遗留，缺口本身仍在。`tests/scripts/test_deploy_embedded.py:155-159` 的 python3 桩对 stdin heredoc 仍直接按 `spa_rc` 退出，生产内嵌 SPA 字节比对逻辑（`scripts/deploy_embedded.sh:242-272`）仍不被任何用例直接驱动；但 `docs/tasks/t0247_deploy_spa_byte_compare_coverage/task.md` 已明确承接该缺口（来源记为 t0242_test_f0006，建议抽函数补单测或喂真实不一致字节），且 `task.py list` 核实 t0247 status 为 draft、内容与该缺口对应，非阻塞覆盖扩展，同意按 `progress.md` Round 2 处置表「遗留 → t0247」结案。
- t0242_test_f0007（minor）：已消除。`src/frontend/scripts/run_e2e.mjs:8` 默认目标确为 7 个规格文件；reviewer 以官方 Playwright CLI 对该 7 文件执行 `--list`（仅清单枚举，未运行浏览器）独立核得 `Total: 32 tests in 7 files`，与实施侧「32 passed」计数一致；`.scratch/e2e_artifacts/.last-run.json` 为 `status: passed`、mtime 2026-12-13T01:36:14+08:00，晚于默认集内全部规格的最近修改（`tests/e2e/sidebar_tree.spec.ts` 00:22:47，其余为 2026-12-12），即该次通过发生在全部规格最终形态之后；`progress.md` Round 2 处置表记 f0007「已修」且收尾报告黑盒行同口径。执行通过本身取自该 artifact（本轮禁重型套件，未重跑浏览器），清单计数与时间线由 reviewer 独立核实，故 AC-0001/AC-0006 的黑盒面记 TICK-VALID、trust_prior。
- t0242_test_f0004（minor）：仍同意遗留至草稿 t0246（`task.py list` 核实 status draft，`docs/tasks/t0246_container_pg_restore_coverage/task.md` 指向镜像内 `pg_restore` 直接覆盖缺口），与 Round 2 结论一致。

### Findings

本轮（Round 3）新发现：0 条。改测方向复核：Round 2→3 交付增量仅 `scripts/deploy_embedded.sh` 的 `abort_before_switch` 统一出口（含 `progress.md` 处置表与 t0247 草稿），无测试文件改动、无断言增删或弱化；危险模式扫描（diff 内 `.skip`/`.only`/恒真断言/`eslint-disable`/`ts-ignore`/`type: ignore`）沿用 Round 2 结论且本轮无新增测试代码。

## 结论

- 前轮 finding 复核：t0242_test_f0006 同意遗留 t0247、t0242_test_f0007 已消除、t0242_test_f0004 仍同意遗留 t0246（证据见上，均以本轮清单枚举、artifact 时间线、草稿状态核实为准，不采信处置表自称）
- 改测方向复核：无「迁就实现」的改测；本轮无测试代码改动
- 本轮新发现：0 条
- 未进表的提示：`test_probe_failure_aborts_before_build_and_switch`（`tests/scripts/test_deploy_embedded.py:281-289`）断言探查失败零 build/switch，但未断言调用日志含回停自启 postgres 的 `stop` 调用，`abort_before_switch` 的回停行为靠代码审读核实而非测试钉住，属低影响覆盖钉子缺口，不另出 finding；本 reviewer 本轮独立复跑 `tests/scripts/test_deploy_embedded.py` 9 passed，并以 `--list` 独立枚举 E2E 清单 32 例，未重跑 Playwright 浏览器门禁、Docker 构建与 PG 全量（重型套件），相应面以 trust_prior 披露
- 总体判断：Round 2 两条 pending minor 处置成立（f0007 已消除、f0006 合规遗留 t0247），三条 important 前轮已消除且本轮无回退，无 critical/important，PASS
- 系统性 follow-up：无（残余覆盖 t0246、t0247 均为既有草稿）

### AC 复验方式

- AC-0001：TICK-VALID，trust_prior。桌面壳删除与 OAuth Web-only 实现层本轮 grep 复核零残留（`src/mail_core/accounts/oauth_flow.py:78-82` 恒 `runtime_mode: 'web'`）；宽屏/360px 布局面以官方入口默认全量 E2E artifact 为据——`.last-run.json` passed（01:36:14，晚于全部规格修改）且 reviewer `--list` 独立核得 32 tests/7 files，浏览器未由 reviewer 重跑
- AC-0002：TICK-VALID，re_verified。本轮独立复跑 `tests/scripts/test_deploy_embedded.py` 9 passed（含 `test_embedded_compose_is_the_sole_stack_topology` 默认仅 postgres+app 与已删入口不存在断言）；`ls` 复核分布式编排、独立备份镜像与桌面栈目录均不存在
- AC-0003：TICK-VALID，re_verified。停机存量/探查失败/SPA 不一致三条脚本级负向用例存在且本轮独立复跑 9 passed 全绿；内嵌 SPA 字节比对逻辑本身未被驱动之残余缺口已合规遗留草稿 t0247（t0242_test_f0006）
- AC-0004：TICK-VALID，trust_prior。真实跨库 drill 与主镜像备份容器用例沿用 Round 2 核实结论；镜像内 `pg_restore` 直接路径仍无覆盖，同意遗留草稿 t0246，本轮未重跑 Docker/PG
- AC-0005：TICK-VALID，re_verified。本轮独立复跑 `.venv/bin/python scripts/check_dep_locks.py --check` 退出码 0，双向一致
- AC-0006：TICK-VALID，trust_prior。行为不变量/部署/锁子集本轮独立复跑全绿；黑盒默认全量以 passed artifact 与 `--list` 32 例清单核对为据，PG 全量 2431 passed/46 failed 且 46 例分布于未触碰子系统的归因沿用 Round 2 的 junit 与 diff 空集核对，本轮未重跑重型门禁

coverage = 3/6

建议合并前人工抽查 trust_prior 项。

verdict: PASS
