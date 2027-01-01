# 测试 (Testing & Verification)

项目质量门禁与验证命令。章节名 `verification_policy` / `verification_notes` / `full_gate_cmd` / `live_verify_guide` 是 preflight、sync 与 skill 的机械锚点，不得改名。环境前置检查（工具链契约测试可成功收集、Markdown 格式化器 `md_kx` 存在、敏感文档门禁扫描通过）仍为开工前置项，对应命令 `pytest .repo_template/tests -q --collect-only -m contract`、`command -v md_kx || true`、`python3 scripts/check_doc_sensitive.py docs --check`，其中敏感扫描同时纳入下方 `full_gate_cmd`。

## verification_policy

project_configured

## verification_notes

模板同步与日常快速门禁只覆盖模板契约、不依赖外部服务的构建/单测和浏览器冒烟：`full_gate_cmd` 运行模板 contract、前端单测/类型检查/生产构建；`live_verify_guide` 运行前端 stubApi 快速 E2E。后端完整 PostgreSQL 套件、真实 IMAP、全栈 E2E 与性能基准依赖外部服务或长时运行，按下方「本地分层门禁与 CI 流水线映射」在 task/release 阶段单独执行，未纳入同步门禁。

当前验证预期：`full_gate_cmd` 三项、`scripts/check_dep_locks.py --check` 离线自洽校验（含运行时依赖锁与基础镜像锁漂移校验）均应零失败通过，`python3 scripts/check_doc_sensitive.py docs --check` 应报 0 违规。下方「历史门禁验证快照」表仅保留早期审阅时点的历史记录，不代表当前代码基线。

## gate_timeout_seconds

1800

## full_gate_cmd

同步与日常快速门禁（模板契约、前端构建链、敏感文档扫描）：

```bash
pytest .repo_template/tests -q -m contract
(cd src/frontend && npm test && npx tsc -b && npm run build)
python3 scripts/check_doc_sensitive.py docs --check
```

## live_verify_guide

浏览器端到端轻量冒烟验证（快速档）：先用下方 stubApi 快速 E2E 确认界面路径；触及运行时代码、界面、API 或配置的改动须按本文下方「全栈端到端真实测试」章节拉起真实 FastAPI + Worker + PostgreSQL + SPA（隔离测试数据库与动态端口，不连接业务 Compose 或生产数据）执行 `python3 scripts/run_full_stack_e2e.py` 做端到端实景验效，证据（截图、日志、trace）留存 `.scratch/e2e_{tid}/`（任务场景）或相应 `.scratch/` 运行目录；纯文档变更声明「无运行时变更（纯文档）」即可，不以 mock/jsdom 单测冒充实景验效。

```bash
# 快速 UI 冒烟测试（基于 stubApi，无外部服务依赖）
npm --prefix src/frontend run test:e2e
```

快速 E2E 包含共享 360px 几何门禁（`tests/e2e/layoutGeometry.ts` 的 `assertNoOverlap`）：`reader_toolbar.spec.ts` 用长邮箱账号断言阅读页工具栏主信息槽与操作槽矩形不相交；该 helper 与模板供各端到端用例复用，禁止复制第二套实现。`mail_body_viewport.spec.ts` 复用同一 360px 模板，用固定宽度表格邮件 fixture 断言 iframe 内文档无横向溢出。`npm run css:check` 的 `check_layout_contracts.mjs` 扫描全部 design-system CSS 的 `@media` / `@container` 宽度（含 min/max 与 range 语法）并与 `breakpoints.ts` 单一来源对账，同时静态守护工具栏操作槽不回归绝对定位；`check_native_select.mjs` 禁止应用源码新增原生 `<select>` / `<datalist>`，并拦截 design-system CSS 中的原生元素选择器（合法 `.ds-select*` 除外）。两者的正反例由同目录 node-test 覆盖，并经 `css:check` 纳入 `test_cmd`。`settings_workspace.spec.ts` 覆盖 360px 分组网格几何、宽屏滚动容器与 360px 底行弹层翻转、真实命中、滚动跟随、外部点击/关闭及嵌套 dialog 首次 Escape 只关弹层。

## Schema / codegen 验证

- **触发路径**：`src/mail_core/api/` (路由与 DTO 改动)、`schemas/openapi.json`、`src/mail_core/db/alembic/versions/`
- **生成命令**：
    ```bash
    python3 scripts/export_openapi.py
    (cd src/frontend && npm run openapi:gen)
    ```
- **验证命令**：
    ```bash
    python3 scripts/export_openapi.py --check
    (cd src/frontend && npm run openapi:check)
    ```

## 门禁类别覆盖清单

|类别|项目对应实现|命令或验证方式|
|:---|:---|:---|
|**前端单元/组件测试**|React 组件与缓存逻辑|`(cd src/frontend && npm test)`|
|**前端类型检查**|全局 TypeScript 强类型|`(cd src/frontend && npx tsc -b)`|
|**前端生产构建**|Vite 生产打包|`(cd src/frontend && npm run build)`|
|**模板契约测试**|工具链合法性冒烟|`pytest .repo_template/tests -q -m contract`|
|**依赖锁与基础镜像一致性**|运行时依赖锁离线自洽、`Dockerfile.mail-core` FROM 标签与 `config/base_images.lock` 双向一致（含 digest 格式）|`python3 scripts/check_dep_locks.py --check`；`KKMAIL_TEST_MODE=unit .venv/bin/python -m pytest tests/scripts/test_check_dep_locks.py --no-cov`|
|**敏感文档防泄漏门禁**|个人邮箱/宿主路径/凭据泄漏扫描|`python3 scripts/check_doc_sensitive.py docs --check`|
|**后端单元/集成测试**|FastAPI + PG + Worker|`scripts/run-mail-core-tests.sh run`|
|**出站代理、Pin-IP 与端点熔断**|CONNECT/SOCKS5 代理 TLS+SNI、双栈超时保留、全局槽位隔离|`KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/pytest --no-cov tests/mail_core/test_net_outbound.py tests/mail_core/test_net_resilience.py`|
|**单一出站安全边界**|强制网关、scheme/端口/数字 IPv4、代理解析 fail-closed、每跳重定向与 Authorization 剥离、配置优先级、默认安全 TLS、隧道泵清理、SVG 415|`KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/pytest --no-cov tests/mail_core/test_net_outbound.py tests/mail_core/test_net_resilience.py tests/mail_core/test_remote_image_proxy.py tests/mail_core/test_translation_service.py tests/mail_core/test_settings_store.py tests/mail_core/test_config.py`|
|**WorkerJob 执行血缘与后台隔离**|强类型 `execution_origin` 契约、后台巡检/IDLE/续跑继承与健康隔离|`scripts/run-mail-core-tests.sh run -k "test_t090 or test_sync_background_lineage or test_sync_backend_handler_isolation"`|
|**结构化故障与诊断白名单投影**|`StructuredFailure` 全链路阶段/errno 留存与严格自由文本 `redact()` 隔离|`scripts/run-mail-core-tests.sh run -k "test_t091 or test_logging_trace_and_redact or test_safe_error_converge_a325 or test_redact_and_poll"`|
|**正交目录状态与系统目录重绑定**|`folders` 三正交状态、`\Important`/前缀角色识别与 1-to-1 重绑定|`scripts/run-mail-core-tests.sh run -k "test_t092 or test_gmail_label_views or test_a320_folder_pause_revival"` 与 `(cd src/frontend && npm test)`|
|**增量水位权威与瞬态队列索引**|`sync_checkpoints.last_delta_settled_at` 调度收口、终态回收资格、24h 保留窗口与部分索引|`scripts/run-mail-core-tests.sh run -k "test_t094 or test_worker_scheduler"`；纯契约 `KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/python -m pytest tests/mail_core/test_t094_contract_unit.py`|
|**单机运行时、巡检门禁与探针**|单一并发预算、进程内账号级 patrol 冷却、Core-Connection `/ready`、看门狗/半开探活、存活戳隔离、唯一单机拓扑与部署门禁（预检→密封备份→构建→切换→`/ready`/`/health`/SPA 一致性）|`KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/python -m pytest tests/mail_core/test_t095_contract_unit.py tests/mail_core/test_t096_fixes_unit.py tests/mail_core/test_a104_pool_kwargs.py tests/scripts/test_deploy_embedded.py`；`scripts/run-mail-core-tests.sh run -k "test_t095 or test_t096 or test_t097 or test_t061_idle_watcher"`；`docker compose -f docker-compose.embedded.yml config --quiet`|
|**Worker 启动模式与就绪配置矩阵**|CLI `--no-worker` 与 `MAIL_CORE_EMBEDDED_WORKER=0` 等价、显式戳缺失/损坏/陈旧门禁、存活戳路径优先级与测试隔离、就绪失败与 LISTEN 断开后恢复重读|`KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/python -m pytest tests/mail_core/test_t098_worker_launch_readiness.py tests/mail_core/test_t096_fixes_unit.py tests/mail_core/test_api_health.py`|
|**统一基线与迁移执行器**|`20261204_0001` 单一基线不变量、`execute_migration` 写前释放只读连接与完整 `compare_metadata` 校验|`KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/pytest --no-cov tests/mail_core/test_clean_slate_invariants.py`；`scripts/run-mail-core-tests.sh run -k "test_migration_validation or test_t099_migration_executor"`|
|**IDLE 席位策略与会话生命周期**|纯策略排序/滞回、真实线程慢关闭与挂起 reader 的席位交接、旧会话迟到状态防护、占用与订阅有效分离、断线重连补偿与后台去重键入队|`KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/python -m pytest tests/mail_core/test_t100_idle_watch_lifecycle.py tests/mail_core/test_t061_idle_watcher.py tests/mail_core/test_t095_patrol_and_idle_fixes.py -k "idle or t100"`；真实 PG `scripts/run-mail-core-tests.sh run -k "test_t061_idle_watcher or test_t090"`|
|**UI 稳定编号与引用**|快捷键、气泡浮标、复制格式与唯一性|`(cd src/frontend && npm test -t uiReference)`|
|**原生下拉控件门禁**|禁止 `<select>` / `<datalist>`，原语 token 化|`npm --prefix src/frontend run css:check`；组件测试 `Select.test.tsx`；双主题 E2E `dropdown_theming.spec.ts`|
|**Gmail 标签回填**|历史 Important 成员一次性回填、三态标签快照、旧 UID 标签重读、版本化完成状态与失败续跑、幂等与 checkpoint 不变|`scripts/run-mail-core-tests.sh run -k "test_gmail or test_t109"`；运维入口 `python -m mail_core --backfill-gmail-labels`|
|**同步控制面意图/计划/目标与写路径原子性**|视图作用域矩阵、维护拓扑、planner 波次准入、数据水位驱动完成、分片逐项写回结算、计划结算提交后应用、进程内 fencing 异常释放与 `sync:{account_id}` 发现键|`scripts/run-mail-core-tests.sh run -k "test_t113 or test_t108 or test_sync_scope_matrix or test_sync_execution_tracking or test_sync_background_lineage or test_delta_cursor"`；`(cd src/frontend && npm test)`；`npm --prefix src/frontend run test:e2e`|
|**写回收敛与统计一致性**|批次自动续跑、意图保护与孤儿恢复|`scripts/run-mail-core-tests.sh run -k test_mark_read_convergence_suite`|
|**连接健康状态机与故障分类**|滑动窗口连续失败、结构化故障分类、`unreachable` 复核与状态广播|`scripts/run-mail-core-tests.sh unit -k "test_account_health_state_machine or test_failure_classification" ` 及 `(cd src/frontend && npm test -t Sidebar)`|
|**MIME 解析错误与前端可见性**|正文/报头/附件名解析失败、API 传递与跨邮件状态隔离|`scripts/run-mail-core-tests.sh run -k test_archive_decode_failure` 及 `(cd src/frontend && npm test -t MessageReader)`|
|**翻译服务、端点规范化与加密密钥**|翻译端点 base URL 补全、私网放行隔离、密码框加密入库零回显、limits 与请求契约；属于 full PG 门禁|`scripts/run-mail-core-tests.sh run -k "test_translation_api or test_translation_service or test_settings_store"`；取证：`.scratch/test_runs/<UUID>/junit.xml` 须包含通过记录|

敏感文档门禁适用边界（`scripts/check_doc_sensitive.py`，t078 重构）：文档**承载值**才可能泄漏，**讨论值**不算泄漏。邮箱、宿主用户路径、`口令长 N 位` 只在值形态区域检测——孤立 `key = value` 赋值的 RHS，或去掉 markdown 标记后整行即单个裸值；散文、表格、代码引用中的示例字符串不进入判定。私钥头（`-----BEGIN ... PRIVATE KEY-----`）与 token 签名（`ghp_` / `github_pat_` / `AKIA` / `sk-`）属高危签名，仍对整行无条件拦截。凭据赋值检测维持 default-deny：仅显式白名单占位、整值模板/环境引用、以及不含任何 ASCII 字母数字的纯散文值放行；同行多个赋值按语句分隔符（`;`、`&&`、`,` 后紧跟新的 `key=`）切成片段逐个判定。未加引号的多词值与散文在形状上不可区分：只取首词作候选值，且其余词使片段非孤立而不进入判定——这是检测原理边界，不是豁免承诺（加引号的多词值会整值捕获并判定）。

扫描边界按目录职责分离：`docs/reviews/**`、`docs/archive/**`、`docs/tasks/**`、`docs/pending/**`、`docs/findings/**`、`docs/spikes/**` 与 `docs/handoff.md` 是已评审入库的归档记录，天然引用示例与占位符，目录扫描时整体排除；当前发布面（`docs/guides/**`、`docs/blueprint/*.md`、`docs/specs/*.md`、根 README）仍全量扫描。显式指定单个归档文件作为 target 时仍扫描，供人工核查。发布面里确属合法的示例值，用带理由的行内 allow marker（`<!-- sensitive-allow: 理由 -->` 或 `# noqa: sensitive 理由`）豁免；无理由 marker 不豁免且本身计一条违规。`.sensitive_ignore` 与脚本内置归档分流保持一致。

## PostgreSQL 测试运行时

环境安装与测试执行分开，复用仓库 `.venv`：

```bash
UV_CACHE_DIR=.scratch/uv_cache uv venv .venv
UV_CACHE_DIR=.scratch/uv_cache uv pip install --python .venv/bin/python -r requirements-dev.txt
```

启动前由操作者设置随机专用 `KKMAIL_TEST_PG_PASSWORD`。禁止复用业务 `.env` 密码。服务采用 `config/test_pg_compose.yaml`；每个 worktree 由 canonical root 派生独立 Compose project（`kkmail_test_<hash>`）与独立 PG/IMAP 容器，PostgreSQL 16 与 Dovecot 仅绑定 `127.0.0.1`，宿主端口由 OS 动态分配并从容器 inspect 读取。不得连接业务 Compose 或挂载业务卷；旧全局 project `kkmail_test` 的遗留资源不视为本 worktree 所有，工具只报告、不回收。

```bash
scripts/run-mail-core-tests.sh run               # 按需建立会话并运行；会话内复用容器
scripts/run-mail-core-tests.sh session-status    # 只读查看会话、容器与空闲状态
scripts/run-mail-core-tests.sh session-end       # 立即回收会话
scripts/run-mail-core-tests.sh unit              # 显式快速模式，不碰测试服务
```

测试服务采用会话生命周期：无测试活动时容器不存在；首次 `run` 按需拉起本 worktree 的 postgres 与 imap，同一会话内连续运行复用同一组容器，只轮换一次性数据库。`KKMAIL_TEST_SESSION_IDLE_S`（默认 900 秒）空闲阈值到期后自动回收，但仅在没有任何可证明活跃或不可核验的 run 时生效：活跃判定以登记的真实包装器/pytest 子进程身份与启动标记（防 PID 复用）为准，运行期间每 10 秒更新 heartbeat 与 `last_activity`；PID 存活、心跳滞后按存活保留，身份核验失败 fail-closed 保留并报告 degraded，绝不按运行时长猜测回收。关闭或 stale 重建前必须证明没有其他活跃 run；分配与注册在同一会话锁内两阶段完成（先登记再建库，会话变更则重试），显式 `cleanup` 同样拒绝活跃 run。异常中断后再次调用按注册表恢复，无需人工指定 run UUID。`run` 每轮创建唯一 `kkmail_test_<UUID>` 数据库，经生产 Alembic 升级后运行 Python 套件；PG/IMAP 动态端口写入会话并传播给测试进程、pg 客户端包装器与全栈 E2E。容器 ID、project、PG cluster system identifier、数据库 comment 和仓库所有权记录必须一致，才允许迁移、fixture 删除和清理。直接 pytest 也执行保护；URL 查询参数一律拒绝。`unit` 明确报告未执行 PG 套件，不代表全量通过。

门禁策略（T5）：默认门禁（无参数或 `run`）必须有测试 PostgreSQL。无活跃会话时 `run` 按需建立会话；仍不可用（例如无 Docker）时以退出码 2 显式失败并给出出路，绝不静默降级为 unit 模式充当基线。`MAIL_CORE_DATABASE_URL` 供应用、E2E 与定向 harness 直连使用；pytest 门禁因 fixture 会 TRUNCATE 全部表，始终只使用专用测试服务上的一次性 owned 数据库，不接受外部 URL。`unit` 仅保留为显式选择的快速模式。

每轮数据库、Blob、备份、临时文件和 JUnit 报告对应 `.scratch/test_runs/<UUID>/`，会话状态对应 `.scratch/test_session/`。正常结束、断言失败、SIGINT/SIGTERM 后清理本轮子进程和数据库，会话保持到空闲回收或显式结束；所有权记录与报告保留。阶段日志输出耗时和状态，不打印数据库 URL 或密码。强制终止后，仅允许指定确切 UUID 回收：

```bash
scripts/run-mail-core-tests.sh cleanup <run_uuid>
```

所有权或实例身份不符时拒绝清理；不扫描删除未知数据库。显式 `stop` 遇到带运行标记的数据库时拒绝停止。每轮使用独立 NOLOGIN owner role 原子标记建库归属，覆盖建库与 comment 写入间中断；creating 状态仅回收所有者匹配的确切数据库，运行态额外要求 comment 匹配。回收范围严格限于本 worktree 派生 project：`docker compose -p kkmail_test` 等无法确认归属的遗留资源拒绝回收并在 `session-status` 输出诊断。

早期测试基础设施任务的用例数量、seed 与运行产物见 [t013 task](../tasks/t0013_test_pg_runtime/task.md) 与 [t014 task](../tasks/t0014_backend_test_isolation/task.md)。

## 后端逐用例隔离与确定性验证

共享 fixture 在独占测试库中清理全部业务表，保留 Alembic 版本。测试仍使用真实 commit、多连接与生产锁；不通过外层 rollback 吞掉跨连接语义。每例停止协调器池、关闭实际 checkout 连接并 dispose Engine，恢复 provider、credential store、dispatcher、鉴权、限流、schema cache 与 SSE 计数，并重置进程内跟踪器/租约/配额状态。setup/teardown 清理失败立即停止套件，禁止污染后续用例。

迁移盖章用例在同一连接事务内清空 Alembic 版本并验证真实插入，连接退出时回滚。共享测试库保留与实际 schema 一致的 head，供后续降级和 `/ready` 用例使用。串接迁移与就绪回归可执行 `scripts/run-mail-core-tests.sh run -k "test_migration_validation or test_t095"`。

快速模式明确不运行 DB 套件；独立单测使用逐项 PG 标记，避免整文件跳过。完整模式拒绝 PG 条件 skip，协议服务未显式启用时的 IMAP 跳过单独报告，不能解释为真实协议验证通过。

固定 seed 可重放全套顺序：

```bash
KKMAIL_TEST_SEED=17 scripts/run-mail-core-tests.sh run
KKMAIL_TEST_SEED=41 scripts/run-mail-core-tests.sh run
```

失败输出包含 seed 与 nodeid；可追加 pytest 参数，例如 `-k test_committed_data_starts_empty` 缩小复现。`tests/mail_core/mailbox_factory.py` 提供确定 UUID、中文 multipart MIME、固定排序时间、重复 Message-ID、多账号/空目录与真实加密 Blob/附件数据，不使用墙钟或随机碰撞建立分页断言。

每轮目录包含 `.coverage`、`coverage.xml`、`coverage.json`、`junit.xml` 和 `test_summary.json`。覆盖仅统计生产 `mail_core`，启用分支覆盖；汇总列出实际收集、执行、错误、跳过原因和未执行清单，不用统一覆盖率百分比代替行为验收。依赖安装单独执行，pytest-cov 缺失会失败，不在测试入口自动安装。

## 前端测试运行时与隔离

前端单测与组件测试采用 Vitest + jsdom 环境，要求 Node >= 20（本地推荐 Node 22/24）：

```bash
(cd src/frontend && npm test)
(cd src/frontend && npm run test:coverage)
(cd src/frontend && npm run lint)
(cd src/frontend && npx tsc -b && npm run build)
```

在测试启动入口 `src/frontend/src/test/test_setup.ts` 中，在导入任何 Zustand store 之前确保将 jsdom 真实存储实例注入 `globalThis.localStorage` 与 `globalThis.sessionStorage`，防止 Node 环境宿主存储影响。

每用例前后执行隔离与清理：

- 重置 Zustand store 至初始状态；
- 清理 `localStorage` 与 `sessionStorage`；
- 清空 TanStack QueryClient 缓存；
- 重置内存 CSRF token；
- 移除测试中绑定的全局 window 事件监听器；
- 卸载已渲染 DOM 组件节点，恢复全局 fetch、timers 与 navigator 替身。

覆盖率报告基于 `@vitest/coverage-v8` 输出至 `.scratch/frontend_coverage`，覆盖范围仅限 `src/**/*.{ts,tsx}` 生产代码，排除测试文件与生成代码。

## 真实 IMAP 与服务商协议契约验证

真实 IMAP 服务由专用测试 Compose 提供（`config/test_pg_compose.yaml` 中的 `imap` 服务，基于 Dovecot，随会话绑定动态 `127.0.0.1` 端口），由 `scripts/run-mail-core-tests.sh run` 随会话启动；`scripts/start-mail-core-imap.sh` 仅用于手工单独拉起本 worktree 的 IMAP 并打印动态端口。服务与业务数据库及业务 Compose 完全隔离，不使用业务口令或生产卷：

```bash
scripts/start-mail-core-imap.sh
scripts/run-mail-core-tests.sh run -k test_imap
```

真实协议层门禁特性：

- **无静默跳过**：完整验证必须确保测试 IMAP 服务处于监听与认证就绪状态；未启用服务时的 PostgreSQL-only 运行不视为真实协议验证；
- **全链路同步验证**：覆盖中文多部分正文、二进制附件落库加密与流式解密校验、相同 Message-ID 邮件处理，以及多轮同步的严格幂等性；
- **增量收敛与服务端可观察性**：测试远端 Flag 变更与删除在本地库的增量同步；验证本地读状态更新经 `push_remote_operations` 写回到真实服务端后能在 IMAP 协议（`\Seen`）上直接观测；
- **安全废纸篓与 TLS 防护**：验证仅移动目标邮件至 Trash，在缺少 MOVE 能力时拒绝不安全的全目录 EXPUNGE；非 SSL 端口开启 TLS 时必须握手失败直接阻断；
- **Graph 服务商传输契约**：覆盖循环/重复 pageToken 检测、过期游标不前进、OAuth token 刷新失败脱敏、429 重试等待及 5xx/超时重试幂等性。普通 CI 不依赖外网真实 OAuth 凭据。

## 全栈端到端真实测试

全栈端到端测试覆盖真实环境（FastAPI、Worker、PostgreSQL、Dovecot、生产 SPA 构建同源托管）：

```bash
python3 scripts/run_full_stack_e2e.py
```

执行流程与环境规范：

- 由 `scripts/run_full_stack_e2e.py` 自动化控制器统筹调度；控制器按本 worktree 会话登记 E2E 活跃 run 并持续 heartbeat，PG/IMAP 端口直接取自会话，不再假设 `15433`/`1143`；
- 动态在测试 PostgreSQL 实例中分配 `kkmail_e2e_<uuid>` 测试库与专属所有者 role，执行 Alembic head 迁移；
- 启动真实 FastAPI 服务（通过 `KKMAIL_FRONTEND_DIST` 挂载 `src/frontend/dist` 生产构建），分配空闲端口并探测 `/health`；
- 启动后台真实 Worker 进程处理同步与入库；
- Playwright 执行 `tests/e2e/full_stack.spec.ts` 验证真实登录认证、Cookie、CSRF 校验、多会话失效、添加 IMAP 账号后 Worker 自动同步与邮件详情展示、XSS 防护过滤、双页面 SSE 实时协同；
- 运行后优雅终止进程，安全销毁测试库与 role，失败时保留截图、日志和 trace 于 `.scratch/`。同时保留 `npm --prefix src/frontend run test:e2e` 作为 4 秒快速 UI 冒烟入口。

## 数据库迁移与结构一致性门禁

数据库迁移质量门禁验证真实 PostgreSQL 下统一基线版本升级、可逆循环与结构一致性：

```bash
scripts/run-mail-core-tests.sh run -k "test_migration_validation or test_t099_migration_executor"
```

验证覆盖：

- **单一统一基线与单 Head 校验**：`src/mail_core/db/alembic/versions/` 当前以单一基线 `20261204_0001`（`CURRENT_HEAD_REVISION = '20261204_0001'`）为唯一 head，由 `tests/mail_core/test_clean_slate_invariants.py` 与迁移门禁严格确保单 head 无分叉、无孤立 revision，且幂等清理存量废弃设置键（`translation_target_lang`、`translation_credential_ref`）；
- **空库建表与全量元数据比对**：全新空库执行 `upgrade head` 初始化全部 ORM 业务表、检查约束、索引与单例种子数据；启动入口（`python -m mail_core`、`--migrate-only`、`--check-migrations`）统一经 `mail_core.db.baseline` 的 `plan_migration` 与 `execute_migration` 执行（独立离线工具脚本已于 t0242 移除，其写路径即该库函数）；无 `alembic_version` 但存在业务表、多头版本或未知旧 revision 的库一律拒绝；`verify_baseline_schema` 以 ORM metadata 为唯一真相，通过 Alembic `compare_metadata` 全量比对列名、PostgreSQL 精确类型、可空性、主外键/唯一约束与索引，存在漂移立即拒绝；
- **检查连接释放与只读门禁隔离**：统一执行器（`baseline.execute_migration`）在只读检查阶段（`SET TRANSACTION READ ONLY`）完成后先销毁检查引擎、彻底释放只读物理连接（在 `pg_stat_activity` 可验证检查 backend PID 已退出），再打开写连接执行初始化或升级，消除检查锁与 DDL 写锁重叠死锁（见 `tests/mail_core/test_t099_migration_executor.py`）。
- **可逆降级再升级循环**：对统一基线执行 `downgrade base` 彻底清理数据库对象，再执行 `upgrade head` 完整恢复，验证 DDL 双向对称可逆；
- **真实完整性约束生效**：断言数据库底层唯一约束、外键级联与 RESTRICT 阻断生效，检验 keyset 索引与 FTS trigram 搜索能力；
- **ORM Schema Drift 校验**：使用 Alembic autogenerate 比较 SQLAlchemy 模型与真实 PostgreSQL catalog 差异，结合显式 catalog 校验确保 0 未登记 drift。

## 真实加密备份与跨库恢复演练

生产备份逻辑支持真实 PostgreSQL `pg_dump`、AES-GCM 封装加密与真实 `pg_restore` 还原到全新目标实例：

```bash
scripts/run-mail-core-tests.sh run -k test_backup_restore_drill_live
scripts/mail-core-backup-restore-drill.sh
```

恢复规范与安全机制：

- **真实客户端与隔离目标**：通过 `restore_backup_package` 驱动真实 `pg_restore` 恢复至独立测试库，并安全解包还原 `blobs.tar` 至目标 Blob 目录；
- **防覆盖与越界阻断**：严格拒绝源库与目标库相同，防止破坏性覆盖生产库；严格校验目标 Blob 目录拒绝路径穿越与越界符号链接；
- **真实业务核验**：恢复后通过独立会话核验账号、邮件、正文、附件关联，并使用密钥解密读取 Blob 确保字节与原始附件完全一致；
- **篡改与伪造拒绝**：校验错误密钥、篡改数据、缺失 Blob 抛出明确异常；声明禁止将 SQL stub 备份伪造为可恢复证据。
- **私有权限与身份边界 (t075)**：覆盖新写入/轮换后 blob 的 `0600` 文件与 `0700` 目录（umask 022/077）、以无关 UID 读取失败、备份容器以应用 UID 读取真实 0600 blob、宿主导出 staging 归属与 0700、恢复后 owner/mode 一致且应用可再次备份。相关入口：`tests/mail_core/test_backup_container_permissions.py`（真实 Docker：应用 UID 备份 0600 blob、宿主导出、无关 UID 拒绝）、`tests/mail_core/test_backup_export.py`（导出/校验/失败不发布/0700/0600）、`tests/mail_core/test_blob_permissions.py`、`tests/mail_core/test_blob_store.py`、`tests/mail_core/test_backup_package.py`。

## 租约、Fencing 与陈旧任务回收测试（单进程）

单进程运行下以进程内注册表验证账号 fencing 互斥、陈旧任务自然回收（模拟已死亡 owner，不依赖真实多进程）：

```bash
scripts/run-mail-core-tests.sh run -k "test_t090_coalescing_and_fencing or test_t108_sync_lease_and_dedupe or test_t0243"
KKMAIL_TEST_MODE=unit PYTHONPATH=src .venv/bin/python -m pytest tests/mail_core/test_t0243_single_process_unit.py --no-cov
```

验证覆盖：

- **同账号串行与合并**：协调器每账号单线程串行、跨账号并行；同 dedupe 键合并入同一任务（claimed 合并记重排后继），不产生并行第二任务；
- **陈旧任务自然 Reclaim**：模拟 owner 死亡后，执行方在自然时间超过 `MAIL_CORE_RECLAIM_STALE_SECONDS`（生产默认 300s）后自动将陈旧任务回收为 PENDING 并重新认领执行；
- **Fencing Token 阻止陈旧提交**：模拟已被替代的旧 owner 重新提交操作时，触发 `FencingMismatch` 异常，保证已推进的 Checkpoint、Message 与 Blob 不被覆盖；重启后由持久化 `remote_operations` 恢复推送；
- **事件通知与回滚隔离**：事务提交后通过进程内总线广播 SSE，未提交或已 rollback 的事务严格不广播（见 test_t0243_single_process_pg）。

原多进程 Worker 进程级混淆测试（真实多容器竞争与 SIGKILL）随分布式栈于 t0242 整体删除；DB 租约/队列认领语义随 t0243 单进程协调器一并退场，由进程内等价用例守护单进程下的 fencing 与回收不变量。

## 大邮箱查询同步与资源使用基准

支持确定性规模大邮箱基准与系统资源用量测量：

```bash
# 自动化测试门禁 (1k 规模)
scripts/run-mail-core-tests.sh run -k test_mailbox_performance_baseline

# 独立命令行基准运行 (支持 1k / 10k / 100k)
python3 scripts/benchmark_mailbox.py --scale 1000 --runs 3 --out .scratch/benchmark_report.json

# 两份基准报告差异对比
python3 scripts/benchmark_mailbox.py --compare .scratch/base.json .scratch/candidate.json
```

核心指标与测试场景：

- **场景覆盖**：首页 keyset 分页（50封）、深 keyset 翻页（逐页推进至后序多页）、中文与 ASCII 全文搜索（tsvector/trigram）、文件夹未读与总数重算、Blob 流式解密读取；
- **度量指标**：延迟分位数（p50、p95）、吞吐（QPS）、进程峰值 RSS 内存、数据库物理体积、Message 表大小、Blob 磁盘空间及 PostgreSQL EXPLAIN 查询计划（确认索引利用）；
- **跨报告对比**：结构化输出各场景延迟百分比变化与资源变动，若运行平台不一致明确警示不可直接比对。

## 本地分层门禁与运行环境

统一本地开发与发版验证的分层门禁命令，消除数据库静默跳过：

### 1. 本地快速与全量门禁矩阵

|分层|覆盖内容|本地执行命令|
|---|---|---|
|**前置契约**|模板契约与工具链冒烟|`pytest .repo_template/tests -q -m contract`|
|**敏感扫描**|个人邮箱/宿主路径/凭据泄漏扫描|`python3 scripts/check_doc_sensitive.py docs --check`|
|**前端全量**|样式/类型/单元/构建/OpenAPI|`(cd src/frontend && npm test && npx tsc -b && npm run build && npm run lint)`|
|**后端快速**|无数据库/内存 Provider 单元|`scripts/run-mail-core-tests.sh unit`|
|**后端全量**|本 worktree 专用 PG + 真实 IMAP（动态端口）|`scripts/run-mail-core-tests.sh run`|
|**翻译链路**|翻译 API/服务用例完整 PG 执行并留 JUnit|`scripts/run-mail-core-tests.sh run -k "test_translation_api or test_translation_service"`|
|**全栈 E2E**|真实 FastAPI + PG + Worker + SPA|`python3 scripts/run_full_stack_e2e.py`|
|**快速 E2E**|轻量浏览器 stubApi 冒烟|`npm --prefix src/frontend run test:e2e`|
|**扩展演练**|备份跨库还原 / 迁移升级 / 租约回收|`scripts/run-mail-core-tests.sh run -k "test_backup_restore_drill_live or test_migration_validation or test_skip_locked_claim_exclusive or test_stale_claimed_job_reclaimed_after_worker_death"`|
|**性能基准**|确定性规模延迟分位数与资源测定|`python3 scripts/benchmark_mailbox.py --scale 1000 --runs 3`|

### 2. CI 工作流映射与运行环境

- **无远程 CI**：仓库不运行 GitHub Actions 远程 CI，测试门禁由开发者在本地直接执行上述矩阵命令进行自验证；
- **真实本地 Docker 运行环境接入**：本地开发与测试环境已接入 OrbStack (arm64) 运行的标准 Docker 基础设施；专用测试服务由官方测试调度门禁 `scripts/run-mail-core-tests.sh` 按 worktree 会话统一调度，每个 worktree 使用独立 compose project、独立 PG/IMAP 容器与动态 loopback 端口，测试库生命周期严格隔离且退出自动清理；
- **权限与环境安全**：避免在远端依赖不透明环境，所有测试数据库与凭据均在本地受控环境中运行。

### 3. 历史门禁验证快照（过时记录，仅供审计追溯）

> **状态声明（过时历史快照）**：下表仅保留 2026-10-27 至 2026-11-11 外部审阅阶段的门禁复跑快照，不代表当前 `main` 基线的测试数量或状态；当前有效门禁要求与预期结果以本文上方 `## verification_notes`、`## full_gate_cmd` 及本地门禁矩阵为准。表中引用的审阅证据见 [A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)。

|证据时间|门禁|结果|可追溯证据|
|---|---|---|---|
|2026-10-27|后端 unit 全量|807 passed，15 failed，280 skipped（收集 1102）|[第四轮 validation](../reviews/review_20261027_021416/validation.md)|
|2026-10-27|前端全量测试（vitest）|46 个测试文件、448 passed，0 failed|[第四轮 validation](../reviews/review_20261027_021416/validation.md)|
|2026-10-27|TypeScript（`tsc -b`）|通过（无诊断输出）|[第四轮 validation](../reviews/review_20261027_021416/validation.md)|
|2026-10-27|后端完整 PostgreSQL 套件|本地 Docker (OrbStack) PostgreSQL/IMAP 测试环境接入验证|[第四轮 validation](../reviews/review_20261027_021416/validation.md)|
|2026-11-10|模板契约|257 passed，1 skipped|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-10|敏感扫描（已跟踪树）|583 个文件 0 违规|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-10|前端全量（vitest + tsc + build + lint）|54 个文件、583 passed，0 failed；`tsc -b` 通过；build 通过；lint 0 warnings|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-10|黑盒 E2E（stubApi）|21 passed|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-10|桌面单测|12 个文件中 10 个通过，oauth 与真实 PG 启停按条件 skip|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-10|后端 unit 全量|1632 passed，8 failed，534 skipped|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-11|后端完整 PostgreSQL 套件（本机 OrbStack，带覆盖率）|2172 passed，1 failed，2 skipped（收集 2175，覆盖率 86%）|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-11|模板契约|257 passed，1 skipped|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-11|敏感扫描（已跟踪树）|585 文件 0 违规|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-11|前端全量（vitest + tsc + build + lint + OpenAPI）|54 文件 583 passed；`tsc -b`、build、`oxlint --deny-warnings` 0 warnings、`openapi:check` 全通过|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-11|桌面单测|12 个 node 测试文件中 11 项通过、oauth 按设计 skip|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-11|黑盒 E2E（stubApi）|21 passed（55.9s）|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|
|2026-11-11|全栈端到端 E2E|8 passed（24.6s），真实 FastAPI + PG + Worker + 生产 SPA + Playwright|[A13 门禁复跑证据](../reviews/review_20261110_135843/a13_gate_rerun.md)|

各 `docs/tasks/t*/` 中记录的其他门禁计数均为对应任务结项时的历史快照。

## 分组侧栏与分组邮件范围验证

组织数据、邮件范围与浏览器交互必须组合验证，不能只测组件状态或仅检查 API 响应：

```bash
scripts/run-mail-core-tests.sh run
(cd src/frontend && npm test && npx tsc -b && npm run build && npm run lint && npm run openapi:check)
npm --prefix src/frontend run test:e2e
python3 scripts/run_full_stack_e2e.py
```

- PostgreSQL 集成测试验证分组 CRUD、删除非空组后保留账号、完整布局原子校验、独立排序、空组与未知组范围、列表/搜索/统计/全部已读，以及最新迁移的降级再升级；测试必须使用专用测试数据库。
- 浏览器冒烟测试验证六类全局分类、分组分类、真实文件夹树和导航布局；真实全栈 Playwright 通过 HTML5 拖拽验证空组、跨组、移出、主列表内排序和分组排序，并刷新后读取服务端确认成员关系与顺序持久化。
- 前端测试覆盖查询 key 按 scope 隔离、分组参数贯通、偏好持久化与设置入口；`schemas/openapi.json` 和生成 TypeScript 必须通过 codegen 漂移检查。

## 供应商账户表单与 OAuth 回调验证

后端：`scripts/run-mail-core-tests.sh run -k "provider_account or accounts_api or oauth_transport or account_credentials" --no-cov`，覆盖真实加密凭据更新、回滚、Microsoft IMAP 拒绝、跨会话/重放/并发回调拦截及多客户端令牌轮换。前端：`npm --prefix src/frontend test`；浏览器：`npm --prefix src/frontend run test:e2e -- provider_account_forms.spec.ts settings_workspace.spec.ts`，覆盖账户表单、帮助弹窗焦点与窄屏输入。

Microsoft 回归：`scripts/run-mail-core-tests.sh run -k "microsoft_oauth" --no-cov`。覆盖 Graph 身份/邮箱/许可、已有账户重新授权、租户与应用不匹配、设备码 interval/slow_down/429、取消/epoch/迟到成功、并发单次轮询、官方地址白名单及日志错误脱敏；Web 运行时三模式（公共客户端粘贴重定向 URL、设备码、`MAIL_CORE_PUBLIC_ORIGIN` 标准 Web PKCE 回调）均经真实 API/隔离 PG 验证，桌面动态端口模式已于 t0242 移除。真实 Entra 注册/2FA/管理员同意不作为模拟通过，需另记真实账号冒烟结果。

## 本地发件箱分页成本

在隔离 PostgreSQL 运行 `scripts/run-mail-core-tests.sh run -k test_outbox_pagination_pg`。固定 600 条可见记录和 50 条页大小，加入 20,000 条更新时间更晚的已受理记录。用独立完整排序结果核对逐页标识和摘要，采集实际查询的 EXPLAIN ANALYZE、缓冲区、过滤行数、循环次数和排序输入。大字段用例先只扩大页外正文与附件，再翻到包含大字段的页面，比较 TOAST 块访问增量，后者作为正对照。

变更索引时，分别比较无索引、全量排序索引和可见项部分索引。回退演练先在独立测试库恢复升级前快照，再依次升级、回退本次索引和重新升级，逐字段比对出站记录、附件引用及 Blob 元数据。演练不启动投递进程。
