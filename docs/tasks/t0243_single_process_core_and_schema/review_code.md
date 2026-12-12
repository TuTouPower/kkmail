# Task review t0243（reviewer_focus: 代码）

- task：`t0243_single_process_core_and_schema`
- spec：`docs/tasks/t0243_single_process_core_and_schema/task.md`
- diff_anchor：`c64ec4256f090ac12bc03e4be8d11e6137bd3808`
- target：`git diff c64ec4256f090ac12bc03e4be8d11e6137bd3808`
- round：1
- reviewed_at：2026-12-13T05:10:00+08:00

reviewed_scope: d26501c602529cec

## Findings

### t0243_code_f0001 - 任务暂存事务边界泄漏（enqueue 合并/flush/续跑提交均先于 commit）

- 严重度：minor
- 锚点：行为缺陷——入队事务回滚后，已合并进池内活跃任务的 payload 或已 flush 的任务仍会执行，与本 task 既定的「暂存、commit 后入队、rollback 丢弃」语义（实施笔记与 `db/events.py` 头注释）不一致
- 位置：`src/mail_core/sync/jobs.py:231`（`enqueue_job` 命中池内活跃 dedupe 时直接原地合并 payload/priority/run_after 并对 claimed 任务置 `_requeue_after_complete`）、`src/mail_core/sync/jobs.py:90`（`flush_pending_tasks` 在调用方事务 commit 前即 `pool.submit`）、`src/mail_core/sync/jobs.py:390`（`complete_job` 的 follow-up 续跑任务在调用方会话 commit 前即提交入池；`src/mail_core/db/events.py:89` 注释亦承认该泄漏）
- 问题：新任务走 Session 暂存可被 rollback 丢弃，但命中池内既有任务的合并（payload target_ids 并集、plan 绑定、requeue 标记）与 flush 提交绕过暂存，回滚不撤销。失败场景：某事务先 enqueue 一个去重任务合并进池内 pending/claimed 任务、随后业务写入回滚——池内任务仍按已回滚事务的 payload 执行一次同步/推送。任务均为幂等同步触发、handler 执行时重读库内现态，故无数据损坏，定级 minor。
- 建议：活跃任务的合并改为同样经会话暂存并在 after_commit 时才合并进池；`flush_pending_tasks` 仅在确定即将 commit 的执行路径中使用或改为在 commit 后合并；`complete_job` follow-up 改为暂存到外层会话 after_commit 提交。

### t0243_code_f0002 - 重启恢复扫描失败被静默吞没（debug 级日志、无重试）

- 严重度：minor
- 锚点：AC-0004「崩溃/重启后由持久化 remote_operations 自动恢复推送」在扫描失败窗口内不成立
- 位置：`src/mail_core/sync/coordinator.py:405`
- 问题：`_recover_pending_remote_operations` 的全部历史入队扫描（`src/mail_core/sync/coordinator.py:371`）失败时仅 `log.debug(..., exc_info=True)` 后返回；若池启动瞬间数据库不可达/未就绪（嵌入式 API lifespan 启动顺序外），pending/in_progress 的 `remote_operations` 本轮不再恢复，直到下一次用户变更再次入队或下一次重启。正常入口先执行迁移再启动 worker，故仅为启动时序窗口，定级 minor。
- 建议：失败改为 warning/error 级日志，并对启动期失败做一次延迟重试（如池线程内周期性重扫 pending remote_operations 账号）。

## 结论

- 本轮新发现：2 条（均为 minor，无 critical/important）
- 未进表的提示：
    - 文件过大（格式化后物理行数，仅提示）：`src/mail_core/backup/package.py` 2040、`src/mail_core/providers/imap.py` 1660、`src/mail_core/api/mail.py` 1127、`src/mail_core/blobs/archive.py` 1103、`src/mail_core/db/alembic/versions/20261204_0001_clean_slate_baseline.py` 1060、`src/mail_core/sync/delta.py` 969、`src/mail_core/accounts/oauth_flow.py` 873、`src/mail_core/sync/remote_push.py` 846、`src/mail_core/mail/application/sync_plans.py` 831。多数为 AC-0006 多行格式化展开的既有大文件（0001 基线迁移由单行压缩展开），无证据表明本 task 新增可拆分逻辑膨胀，不出 finding。
    - AC-0006 字面细节：无前端 dist 时已删 POST 接口返回 404；有 dist 时 SPA GET catch-all（`src/mail_core/api/app.py:265`）使已删 `POST /api/mail/sync/activity` 返回 405 而非 404（接口本身已不存在、无 handler 暴露），不影响「不再暴露」语义，不出 finding。
    - `src/frontend/src/design-system/motion.tsx` 的 RollingNumber aria-label 改动超出 spec 非范围所列「仅同步生成类型」字面范围，但属可访问性增强且为 E2E 确定性读取（aria-label）提供稳定面，未改 SSE/渲染逻辑语义；其与 `tests/e2e/full_stack.spec.ts` 同步改动的测试有效性归 test 轴判定。
    - 圈复杂度未单独量化（无项目工具结果）；已人工扫读新增 `coordinator.py`/`jobs.py`/`dispatcher.py`/`delta.py` 关键路径，未见高复杂度产出可观测缺陷的分支漏处理。
- 总体判断：AC-0001~AC-0006 实现层打勾真实成立；AC-0007 未勾属实——全栈 E2E AC-005 双页 SSE 收敛用例未通过（7/8），AC-0007 字面「全部通过」未满足，按门禁规则任一 TICK-VOID 即 FAIL。实施笔记（`progress.md` 实施笔记第 39 行、收尾报告）记录基线 `c64ec425` 独立 worktree 复现同为 1 failed/7 passed 并给出 NumberFlow 徽章文本与后台页时序机制，该记录与本 diff 中仅触及徽章 aria 呈现、不触 SSE 投递逻辑的代码事实相容，无本次回归证据；但基线复跑的原始日志/产物未随交付保留在工作区 `.scratch/`（仅有本分支 trace 与截图），reviewer 无法从交付物独立复验基线同败，故只能 trust_prior。处置建议：保持 AC-0007 未勾与 FAIL，由主会话裁定继续修复 AC-005 脆弱用例（归 t0245 前端范围）或由用户显式豁免并补保留基线复跑产物，不得替 AC-0007 补勾或以基线声明直接翻 PASS。
- 系统性 follow-up：无（AC-005 脆弱用例沉淀于既有 t0245 前端重构范围，不重复建 task）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。迁移 `20261212_0002_single_process_17_tables.py` 删 14 表清单、内联列回填与 alias 承接、`baseline.py:65` 白名单清空、ORM 17 表断言（`tests/mail_core/test_t0243_single_process_unit.py:38`）与 PG 存量保数用例（`tests/mail_core/test_t0243_single_process_pg.py:54`）代码逐项核对一致。
- AC-0002：TICK-VALID，re_verified。`coordinator.py:31` 优先级（按需正文→远端写回→前台→后台）与每账号单线程串行（`coordinator.py:319`、`422`）实现真实存在，单测覆盖优先级顺序、同账号 peak==1 与跨账号不阻塞（`test_t0243_single_process_unit.py:127`、`:166`）。
- AC-0003：TICK-VALID，re_verified。`delta.py:471` 同连接单次 fetch（≤1MiB、仅新信、调用点 `delta.py:738`），`_prefetch_inline_mimes` 已删除且无残留引用；`tests/mail_core/test_delta_archive_integration.py:150` 断言 `fetch_mime.call_count == 1`。
- AC-0004：TICK-VALID，re_verified。`remote_operations` 持久化表保留，池启动恢复扫描在 `coordinator.py:371` 对 pending/in_progress 账号重入队推送（失败窗口见 f0002，minor）；其余 Gmail 派生视图/三轴状态/健康语义文件在本 diff 中仅格式化与队列存储层替换，无语义删除。
- AC-0005：TICK-VALID，re_verified。事件经 `db/events.py:19` after_commit 发布、rollback 丢弃（`:78`），环形总线落后窗口返回 None 并由 `api/sse.py:139` 转 `client.resync_hint`；`/ready`（`api/app.py:198`）查 DB+schema+协调器且源码无 `worker:heartbeat` 写入；PG 提交/回滚用例断言真实（`test_t0243_single_process_pg.py:167`）。
- AC-0006：TICK-VALID，re_verified。reviewer 独立 tokenize 扫描 `src/mail_core` 分号同行挤压为 0；6 路径在源码与 `schemas/openapi.json` 中均无残留（仅保留 `sync/plans/{plan_id}` 单计划视图与 intents）；HTML 预览提取仅 `mail/domain/html_text.py` 一份权威实现（另一处 HTMLParser 为远程图片 URL 提取，用途不同）；死模块在源码树消失。
- AC-0007：TICK-VOID，trust_prior。task.md 未勾选且字面未满足：全栈 E2E 7/8，AC-005 双页 SSE 收敛未通过；基线同败仅有实施侧文字记录、无保留的基线复跑产物可独立复验（工作区 `.scratch/` 仅见本分支 trace/截图），无法 re_verified，故标 TICK-VOID 并判 FAIL。

coverage = 6/7

verdict: FAIL

## Round 2 (2026-12-13T06:03:39+08:00)

reviewed_scope: 9afd26aee29dc4d8

### 前轮 finding 复核

- `t0243_code_f0001`（minor，任务暂存事务边界泄漏）：已消除。`sync/jobs.py:95` 新增合并前快照（入队命中活跃任务于 `jobs.py:334`、flush 于 `jobs.py:195` 均先拍快照），最外层 rollback 时 `db/events.py:99` 调 `restore_pending_merges` 按 LIFO 恢复 payload/priority/origin/run_after/requeue 标记并移除仍 pending 的已 flush 任务（`jobs.py:119`），commit 时丢弃快照（`db/events.py:64`）；`complete_job` 续跑在真实 SQLAlchemy Session 上改为暂存至 after_commit（`jobs.py:497`）。残留理论窗口：savepoint 回滚时 `db/events.py:88` 提前返回不恢复快照，但仓内两处 `begin_nested`（`mail/storage/folder_stats.py:31`、`mail/application/remote_ops.py:181`）内均无 enqueue 调用，无可达路径，仅作提示不另立 finding。
- `t0243_code_f0002`（minor，重启恢复扫描失败吞没）：已消除。扫描失败改 warning 日志并返回 False（`sync/coordinator.py:446`），`start()` 失败后启动一次性延迟重试线程（5s，`_stop.wait` 可打断，`coordinator.py:396`、`:404`）；单测 `test_coordinator_recovery_scan_failure_warns_and_retries` 以首调失败、次调成功的工厂真实断言告警文本与恢复推送执行（`test_t0243_single_process_unit.py:492`）。

## Findings

本轮新发现：0 条。

## 结论

- 本轮新发现：0 条（无 critical/important/minor 新增）
- 未进表的提示：
    - 快照恢复未见专门 rollback-restore 用例（`tests/` 内 grep 无 `restore_pending_merges` 引用），属测试覆盖面问题，归 test 轴；实现路径已逐行核对。
    - `coordinator.py:79` `backoff_floor` 对 naive tz 的 `_backoff_until` 字符串与 aware `run_after` 比较存在理论 TypeError 面，但生产唯一写点 `fail_job` 写入 aware isoformat，无可达路径。
    - Round 1 结论段中的文件过大清单与圈复杂度未量化提示保持不变；本轮修复未新增大文件。
- 总体判断：Round 1 双轴 FAIL 的 code 侧两条 minor 已真实修复，修复过程顺带恢复的 `_retention_gap_plan`（`api/sse.py:120`，Round 1 时为潜伏 NameError）与 backoff floor 语义经核对正确；AC-0001~AC-0007 重新打勾全部成立，AC-0007 的 E2E 归因纠正属实（Round 1 失败根因为本 diff 新增 `ariaValue` 误读 `.list-count` 首个 aria-label=总数， helper 改读第二个未读节点与 `MessageList.tsx:524` 渲染顺序一致），予以 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。17 表终态与迁移代码自 Round 1 核验未变（本轮修复未触迁移与模型），PG 存量保数用例本轮扩种子至分组/正文/附件/凭据/checkpoint/白名单并断言 downgrade 往返（`test_t0243_single_process_pg.py`），全量 PG 日志 2191 passed。
- AC-0002：TICK-VALID，re_verified。每账号串行与优先级未变；新增 backoff floor 合并保护经核对：`jobs.py:153` `_merge_into_pending_job` 与 `coordinator.py:185` `_merge_into_locked` 均保 floor 不提前唤醒，`merge_payload` 保留 `_backoff_until` 标记（`coordinator.py:92`）。
- AC-0003：TICK-VALID，re_verified。一站式 fetch 选择分支代码未变，本轮新增超大/边界/未知体积/异常隔离/超长 MIME/已存在单测与 PG 超大留待批处理用例，断言真实（`call_count == 1` 与分支返回逐项核对）。
- AC-0004：TICK-VALID，re_verified。恢复扫描失败 warning+延迟重试一次已修复并有真实执行断言的单测（见前轮复核 f0002）；`remote_operations` 持久化与防覆盖语义未变。
- AC-0005：TICK-VALID，re_verified。`_retention_gap_plan` 已按基线语义恢复（`api/sse.py:120`，payload 含 pruned_through_seq)，replay 六例断言覆盖 initial/malformed/epoch_mismatch/cursor_ahead/正常回放/retention_gap/gap_too_large/replay_truncated/账户过滤（`test_t0243_single_process_unit.py:264` 起），`close_session_streams` 切流用例真实。
- AC-0006：TICK-VALID，re_verified。已删 POST 接口严格 404 已修复：SPA catch-all 全方法化并以 `route.matches` 区分真实路由方法不符 405 与无匹配 404（`api/app.py:265`），PG 用例恢复严格 `==404`（`test_t0243_single_process_pg.py:385`）；reviewer 独立 tokenize 重扫分号挤压为 0。
- AC-0007：TICK-VALID，trust_prior。依赖实施侧日志产物且 reviewer 已逐项核验：`.scratch/full_pg_r1fix.log` 末行 2191 passed/1 skipped EXIT:0、`.scratch/e2e_r1fix.log` 8 passed EXIT:0（含 AC-005 双页 SSE 收敛 3.1s 通过）；E2E helper 修复成立（`listUnreadValue` 读 `.list-count` 第二个 `[aria-label]`，对应 `MessageList.tsx:524` 总数→未读渲染顺序）；unit 1515 与前端 counts 无保留日志、依赖实施记录。

coverage = 7/7

verdict: PASS
