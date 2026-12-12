# Task spec

## 背景

用户已明确锁定产品唯一运行与交付形态：**仅需单机、单进程 Docker 容器化部署并通过浏览器访问（辅以 CLI/API Key 自动化），永久不需要 Electron 桌面客户端，也不需要多机多容器 `distributed` 分布式部署栈**；当前仅单用户使用，允许零兼容包袱一次性清理。

全仓审视（见 `review/` 报告）发现当前交付面存在四大基础设施债务：

1. **桌面端全栈沉重且零使用价值**：包含 `src/desktop/` 整套 Electron 主进程/便携 PostgreSQL 管理器、PyInstaller sidecar 与跨平台 PG 下载脚本、前端 macOS 无边框标题栏占位与 `kkmail:wake` 事件、后端 `KKMAIL_SIDECAR` 握手及桌面动态端口 OAuth 分支；
2. **双 Compose 栈导致单机部署缺少数据安全闭环**：`scripts/deploy_mail_core.sh`（分布式栈）拥有只读 schema 预检与升级前自动密封加密备份，而实际使用的单机脚本 `scripts/deploy_embedded.sh` 缺少这两道核心防线，且主应用镜像缺少 `pg_dump`/`pg_restore`；
3. **离线基础镜像锁与编译脚本失步**：`Dockerfile.mail-core` 已更新基础镜像标签，但 `config/base_images.lock` 与 `scripts/check_dep_locks.py` 仍停留在旧版，预检检查旧标签放行而构建时去拉新标签；
4. **失效门禁与废弃历史资产**：`tests/mail_core/test_clean_slate_invariants.py` 的人为 50% 物理行数上限断言当前已在 `main` 失败（且含引用不存在分支 `backup/pre-rebuild-baseline` 的空转测试）；`requirements-ci.in`/`.lock` 全仓零引用；`scripts/migrate_from_legacy_db.py` 及其 10 个旧版 SQLite 迁移测试、`scripts/migrate_to_unified_baseline.py` 与 `scripts/mail-core-chaos-lease.sh` 均已过时。

本 task 一次性移除桌面端、分布式多容器栈与废弃工程资产，将唯一单机单进程容器部署与升级前密封加密备份闭环确立为唯一事实来源。

## 契约区

### 范围

- 彻底移除 Electron 桌面端全栈：删除 `src/desktop/`、`scripts/build-sidecar.sh`、`scripts/fetch-pg-binaries.sh`、`tests/scripts/test_fetch_pg_binaries_helpers.sh`、`docs/guides/desktop.md`、前端 `desktopShell.ts` 及全部 `.mac-desktop-shell`/`.mac-titlebar-*`/`-webkit-app-region`/`kkmail:wake` 桌面专属 UI 与样式分支、后端 `KKMAIL_SIDECAR` 端口 0 握手、`runtime/bootstrap.py` Windows `msvcrt` 锁与 `oauth_flow.py` 桌面动态 localhost 回调模式（保留纯 Web 三种微软授权方式：公共客户端粘贴重定向 URL、设备码与配置 `MAIL_CORE_PUBLIC_ORIGIN` 后的标准 Web PKCE 回调）。
- 彻底移除多容器分布式部署栈：删除 `docker-compose.mail-core.yml`、`Dockerfile.mail-core-backup`、`scripts/deploy_mail_core.sh`、`scripts/mail-core-chaos-lease.sh` 及对应分布式部署/多进程混沌抢锁测试。
- 收敛唯一单容器部署与密封备份闭环：将单机单进程编排确立为唯一 Compose 入口（保留共享数据卷与 `127.0.0.1:37281` / `5433` 端口边界及 `0600`/`0700` 私有权限边界）；主镜像内提供与数据库主版本匹配的 `pg_dump` / `pg_restore` 工具；唯一单机部署脚本在构建/停机/重启前强制执行只读 schema 预检与密封加密备份并校验包完整性，失败即中止且不发布半成品，部署完成后校验 `/ready`、`/health` 与静态前端资源一致。
- 修复离线构建与依赖锁一致性：对齐 `Dockerfile.mail-core`、`config/base_images.lock` 与 `scripts/check_dep_locks.py` 的基础镜像标签与运行时版本，新增静态一致性校验确保 `Dockerfile` `FROM` 标签与 `base_images.lock` 漂移即失败。
- 清理废弃历史资产与失效门禁：删除 `requirements-ci.in`、`requirements-ci.lock`、`scripts/migrate_from_legacy_db.py`（及旧版 SQLite 迁移测试）、`scripts/migrate_to_unified_baseline.py`；移除 `tests/mail_core/test_clean_slate_invariants.py` 中的人为物理行数上限断言、表数/路径数硬编码死锁与引用不存在 Git 引用的空转测试（保留有效的行为不变量断言）。
- 同步更新 `docs/blueprint/testing.md`（从 `test_cmd` 移除桌面端测试）、`docs/blueprint/architecture.md`、`docs/guides/deployment.md`、`docs/guides/upgrade.md`、`docs/guides/security.md`、`docs/guides/release.md`、`AGENTS.md` 与 `README.md`。

### 非范围

- 不在本 task 内修改数据库 30 张表结构、同步引擎队列或后台单进程状态机（归属 `t0243`）。
- 不在本 task 内修改收件别名提取逻辑（归属 `t0244`）或前端搜索排序与统计聚合逻辑（归属 `t0245`）。
- 不改变任何邮件安全沙箱、远程图片代理、出站网关、会话 Cookie/CSRF、加密 Blob `0600`/`0700` 权限或独立密钥密封备份加密格式。
- 不触发真实生产环境的部署、镜像推送或 `git push`。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：浏览器访问网页版时，无论在桌面宽屏还是 360px 窄屏视口下，侧栏展开/收起按钮与顶部工具栏布局正常，不存在为桌面无边框窗口预留的假标题栏空白区、窗口拖拽区或桌面外壳探测逻辑，且微软 OAuth 仅暴露 Web 运行态（粘贴重定向 URL、设备码与可信 HTTPS Origin 回调）。
- [ ] AC-0002：仓库仅保留唯一一套单机单进程容器编排与部署脚本，Compose 配置校验通过且仅包含数据库与单一应用计算服务；多容器分布式编排、独立备份镜像及桌面端构建/打包入口均已彻底移除。
- [ ] AC-0003：唯一单机部署脚本在执行构建与服务切换前，依次强制完成“只读数据库预检 → 应用 UID 执行密封加密备份并校验备份包完整性”；任一前置检查失败时脚本返回非零退出码、不发布半成品备份包且不中断运行中容器；构建并重启完成后验证 `/ready`、`/health` 与对外提供的 SPA 静态资源与镜像内构建产物一致。
- [ ] AC-0004：容器镜像内可执行密封加密备份与跨库恢复全链路（含 `0600`/`0700` Blob 私有权限保持与独立备份密钥校验），恢复后可完整解密读取已归档邮件与附件。
- [ ] AC-0005：容器构建所声明的全部基础镜像标签与离线镜像锁清单完全一致，且自动化校验在两者出现任一标签不一致时直接报错失败；依赖锁离线自洽校验通过，不再残留无人引用的远程 CI 锁与旧版 SQLite 迁移工具。
- [ ] AC-0006：后端行为不变量测试套件全部通过，不再因物理代码行数上限、固定表/路由数死锁或不存在的 Git 基线引用而误报或空过；`test_cmd`、`blackbox_verify` 及后端核心门禁全绿。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-0001 由前端 Vitest、CSS 契约门禁、Playwright E2E 与后端 OAuth 单元测试验证；AC-0002/AC-0003/AC-0005 由脚本测试、Compose 静态校验与锁一致性单测验证；AC-0004 由真实 Docker / 隔离 PostgreSQL 加密备份跨库恢复演练验证；AC-0006 由 `test_cmd`、`blackbox_verify` 与后端套件执行验证。

## 上下文区

- 关联 spec：docs/specs/testing_quality.md
- 来源：用户 2026-12-12 架构审视决策与 `review/` 审计结论（单机单容器 + 浏览器访问、退场桌面端与分布式栈、补齐单机备份闭环）

### 有意不测

- 真实公网 Docker Hub 拉取与生产主机在线切换：离线锁校验与部署脚本门禁通过本地隔离桩与 `docker compose config` 验证，不触碰运行中生产容器。

### 测试策略

- 脚本与部署门禁测试：覆盖单机部署脚本预检失败阻断、备份失败清理 staging 且不中断现网、基础镜像标签与 `base_images.lock` 漂移拦截、`check_dep_locks.py --check` 自洽校验。
- 备份恢复演练：在隔离测试库中通过真实 `pg_dump`/`pg_restore` 验证密封加密备份生成、完整性校验、`0600`/`0700` 权限重建与跨库解密还原。
- 前后端回归：运行完整前端 Vitest + `tsc -b` + `build` + `lint` + `css:check` + Playwright 32 项冒烟；运行后端单元测试与 `test_clean_slate_invariants.py`、OAuth Web 路由测试；运行 `pytest .repo_template/tests -q -m contract` 与 `python3 scripts/check_doc_sensitive.py docs --check`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。主镜像基础标签、密封备份包格式、`execute_migration --check-migrations` 及 Web OAuth 路径均已在当前仓库中核实。

### 风险与回退

- 风险：删除 `Dockerfile.mail-core-backup` 时若未同步在主镜像中保证与 PostgreSQL 主版本匹配的 `pg_dump`/`pg_restore`，会导致单容器内备份失败；必须在删除前以隔离恢复演练确认主镜像备份/还原端到端可用。
- 风险：清理前端 `.mac-desktop-shell` CSS 时可能误伤常规 Web 工具栏断点布局；通过 `css:check` 与 Playwright 360px 几何门禁兜底。
- 回退：本 task 不做数据库结构变更，整体 `git revert` 单次实现 commit 即可完整恢复。

### 依赖与约束

- 无前置 task 依赖；为后续 `t0243`（单进程内核与一次性数据库重塑）扫清桌面端与多容器测试/部署包袱。
- 严格遵循数据安全与私有权限边界：Blob 维持应用 UID `0600`/`0700`，备份密钥与 Blob 密钥严格分离，不向公网暴露默认绑定端口。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：移除桌面集成（Electron）与分布式扩展拓扑描述，收敛为唯一单机单进程容器拓扑。
- `docs/blueprint/testing.md`：更新 `test_cmd` 与门禁矩阵，移除桌面单测/打包冒烟、旧 SQLite 迁移与多进程混沌抢锁条目，补充单机密封备份与镜像锁对齐校验。
- `docs/blueprint/conventions.md`：移除 Electron preload / macOS 交通灯标题栏与原生剪贴板 IPC 约定，保留 Web 浏览器剪贴板安全边界。
- `docs/specs/testing_quality.md` 与 `docs/specs/account_connection.md`：登记本 task 并移除桌面端回调说明。
- `docs/guides/deployment.md`、`docs/guides/upgrade.md`、`docs/guides/security.md`、`docs/guides/release.md`、`AGENTS.md`、`README.md`：同步唯一单容器部署、备份与发版手册。
