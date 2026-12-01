# kkmail

kkmail 是基于 mail-core 的现代化自托管多账号邮件客户端（FastAPI + PostgreSQL + React SPA + Electron 桌面端）。产品范围不含发信、联系人与系统通知，浏览器扩展永久 out of scope (wontfix)。

本项目最初 fork 自上游开源项目 [`assast/outlookEmail`](https://github.com/assast/outlookEmail)，分叉基线为上游 3.0.20 版本（上游 Commit `498cd35358d687600b5dd7fd9cb79ff59cd18296`，本地历史对应 Commit `97184eba1d6eaf7087727a99eb01d54304ad14a0`：`release: prepare 3.0.20 — 邮件转发收件人与关键词筛选`）。自该基线之后，项目已彻底推倒重构为 mail-core + React SPA + Electron 架构，与原项目完全脱钩并独立演进。

本项目使用模板仓 repo_template。此声明必须保留，消费仓不得删除。

## 开发铁律

- **架构至上**：始终选择最优雅、彻底、纯粹的顶层设计与架构方案，**完全忽略开发难度与改动工作量**。
- **数据安全**：数据必须做好备份与迁移：破坏性升级前验证备份可恢复、迁移路径可回退；生产数据未经批准，绝不准直接移除。
- **简洁实现**：选择能够完全满足当前需求的最简单实现。避免推测性的抽象、配置和间接层。
- **优先复用**：实现前先检查项目中已有依赖是否够用，是否有相关的开源方案；成熟且维护良好的库优于自造，没有明确理由不重复实现常见功能。
- **拒绝妥协**：严禁使用临时补丁或局部修补来规避底层重构；发现设计缺陷时必须从根因修正，必要时彻底重构或重写。
- **零兼容性负担**：直接执行破坏性变更，**完全不需要考虑前后兼容**。

## 项目目录与读写规则

|路径|用途|写权归属|
|---|---|---|
|`src/`|源码根；后端、前端、桌面端具体目录见下|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修；debug 复现不得写入|
|`src/mail_core/`|后端唯一实现（FastAPI + PostgreSQL + Worker）；分层见 `src/mail_core/README.md`|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修|
|`src/mail_core/db/alembic/`|数据库迁移；数据模型改动必须附带迁移|仅在 task 执行期修改，或经授权由 `pending-fix` 在 main 直修|
|`src/frontend/`|前端唯一实现（React SPA，由 mail-core 同源提供）|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修|
|`src/desktop/`|Electron 桌面端主进程与 PostgreSQL 管理器|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修|
|`tests/`|测试套件（后端单测/集成测试与 E2E）|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修；debug 复现不得写入|
|`scripts/`|项目构建、迁移与开发脚本|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修；debug 复现不得写入|
|`docs/reviews/review_*/`|多路 review 会话产物（内部或外部评审生成）|报告`review_*.md` 入库；`_meta/` 过程文件已 gitignore；确认过时由 `repo-hygiene` 迁 `docs/archive/reviews/`|
|`assets/`|静态资产源文件|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修；debug 复现不得写入|
|`.repo_template/docs/task_template/`|task 文件模板（非工作项）|只改模板本身|
|`.repo_template/docs/review_prompts/`|review prompt 模板|改审查标准时更新|

<!-- repo-template:begin -->

## 目录与读写规则

|路径|用途|写权归属|
|---|---|---|
|`docs/specs/<slug>.md`|需求级 spec；front matter `slug/status/tasks` 派生清单|task 收尾时累积更新；废弃置 `status: retired`，不迁移目录|
|`docs/tasks/{tid}_{slug}/`|task 终生固定工作区兼**状态权威**（backlog 起即存在，原位表达 `backlog / active / done / dropped`，不迁入 archive）；含执行回执 `handoff.json`|`task.md` / `progress.md` 正文由实现侧写；执行回执由 `finish` 生成，不手写；`progress.md` front matter 只经 `.repo_template/scripts/task.py`；reviewer 写 `review_code.md` / `review_test.md`（`single` 级写 `review_general.md`）|
|`docs/handoff.md`|项目交接记录（固定维护当前上下文，历史由 Git 保存）|记录须含 branch 与交出时 head_commit|
|`docs/pending/pNNN_{slug}.md`|待办总账（一条目一文件，统一`pNNN`，原位表达 `todo / parked / closed`，不进 Archive）|条目创建与状态维护只经`.repo_template/scripts/pending.py`；skill 流程见`.repo_template/docs/usage.md`「skill 调用」|
|`docs/findings/dNNN_{slug}.md`|已验证的技术发现（一条目一文件，跨 task 复用，`dNNN`）|条目创建只经`.repo_template/scripts/findings.py`；只新增与就地修订，不迁 archive；spike 收尾或日常验证出的事实写入|
|`docs/blueprint/`|当前长期真相：架构、领域、约定、决策、测试|finalization 时更新；写代码或文档前读`conventions.md`，改跨模块行为前读 `architecture.md`，历史取舍读 `decisions/`。门禁命令在 `testing.md` 的 `## doctor_cmd` / `## test_cmd` / `## blackbox_verify` 章节。`architecture.md` / `domain.md` 是模板仓占位符，**消费项目复制后自行填充**，未填充前不视为权威。`conventions.md` / `testing.md` 是模板默认，复制后按技术栈修改，不是空壳|
|`docs/reviews/review_*/`|多路 review 会话产物（my-review 等外部评审生成）|报告`review_*.md` 入库；`_meta/` 过程文件已 gitignore；以最近 5 个为上限；超出一律由 apply 内置 reviews 迁移删除（含 `_meta/`、被引用或未跟踪目录），不因引用保留；Git 历史保留|
|`docs/spikes/{sid}_{slug}/`|技术 spike（`report.md` 必需；有实验代码建 `code/`）|目录创建只经`.repo_template/scripts/spikes.py new`；流程见 `task-work`“实施”中的未知契约处理；结论入 `docs/findings/`；完结原位标 completed 或 superseded，不迁入 archive|
|`docs/guides/`|给人看的使用指南|给人读，不写 agent 行为规则|
|`docs/archive/`|消费仓自有历史（研究、蓝图、旧计划等）；模板不管理|日常只追加；模板迁移不删除|
|`schemas/`|跨服务接口契约|改契约走 task 流程|
|`config/`|配置（默认 + 环境覆盖 +`.env.example`）|仅`.env.example` 入库；真值写本地 `.env`|
|`src/` `tests/` `assets/`|源码、测试、静态源|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修；debug 复现不得写入|
|`scripts/`|用户项目脚本|仅在 task 执行期按 spec 修改，或经授权由 `pending-fix` 在 main 直修；debug 复现不得写入|
|`.repo_template/`|模板工具链（skills、scripts、docs、hooks）|仅模板演进时修改；细目与写权见`.repo_template/docs/usage.md`|
|`artifacts/` `data/` `.scratch/`|产物、项目程序运行数据、一次性草稿|运行与草稿；`artifacts/` `data/` 须点名才清；`.scratch/` 默认由 `repo-cleanup` 清理，无主随时清，有主超过 3 天未修改也清，不放需长期保留的文件，长期保留放 `local/`；debug 复现和临时实验只写`.scratch/`（已 gitignore）；需保留的 spike 验证材料写 `docs/spikes/{sid}_{slug}/code/`|
|`local/`|用户私有本地文件：备份、大文件、参考资料等不入库内容（已 gitignore；目录随模板存在，`.gitkeep` 占位）|只属于用户：工具链不扫描、不清理、不链接；agent 未经用户点名不读写；task worktree 需要时在 `.worktreeinclude` 声明 `/local/`|

## 开发原则

- specs driven：需求拆分为可独立验证的 task，填写 `task.md`（契约区行为 AC 须非空）；版本号、底层库选型、目录结构不写进行为 AC，需要长期约束的写 `docs/blueprint/decisions/YYYYMMDD_<slug>.md`。
- TDD：可测部分先红后绿；测试须触达生产逻辑。实现变更让旧测试语义失效时，新增覆盖新语义的测试；旧测试原样保留或整体删除并写明理由，**禁止就地把旧测试的预期改成当前实现的输出**。
- 用户未明确要求修改，且当前任务不在获准写入的 skill 流程中时，禁止修改未被 gitignore 的代码文件。
- task 状态以 `task.py effective-status` 为准；进行中 task 的状态在其合并前不进主干，细则见 `.repo_template/docs/usage.md`「task 状态读取」。
- 每个 task 恰好一个实现 commit；review 失效的修复见 `.repo_template/docs/recovery.md`；创建期和状态维护 commit 分开。每个 commit 必须独立可验证，有工程意义。
- 发现 commit 混入不属于当前工作的改动时，立即停止工作并向用户汇报；未经用户确认，不继续提交、合并或修正。
- 使用 `.repo_template` 提供的工具链、skills、hooks、模板文件时发现缺陷，不静默处理、不自行绕过或修改，报告用户决定。
- task 状态：`backlog` / `active` / `done` / `dropped`。
- 开发工作流的设计见 `.repo_template/docs/architecture.md`，使用见 `.repo_template/docs/usage.md`，多会话恢复见 `.repo_template/docs/recovery.md`，模板同步与升级见 `.repo_template/docs/sync.md`。

<!-- repo-template:end -->
