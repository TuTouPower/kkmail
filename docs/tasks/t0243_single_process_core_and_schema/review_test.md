# Task review t0243（reviewer_focus: 测试）

- task：`t0243_single_process_core_and_schema`
- spec：`docs/tasks/t0243_single_process_core_and_schema/task.md`
- diff_anchor：`c64ec4256f090ac12bc03e4be8d11e6137bd3808`
- target：`git diff c64ec4256f090ac12bc03e4be8d11e6137bd3808`
- round：1
- reviewed_at：2026-12-13T05:12:02+08:00

reviewed_scope: d26501c602529cec

## Findings

### t0243_test_f0001 - 已删接口 404 断言在失败后放宽为 (404, 405)（改测迁就实现）

- 严重度：important
- 锚点：AC-0006（「6 个零调用接口不再暴露（访问返回 404）」）
- 位置：`tests/mail_core/test_t0243_single_process_pg.py:211-212`（`test_deleted_endpoints_return_404`）
- 问题：现行断言 `assert resp.status_code in (404, 405)` 接受两种状态码。已有运行证据 `.scratch/test_runs/c4bcfdbd565f48f7b3480a8a8a10d1f7/junit.xml` 记录该用例以 `assert 405 == 404` 失败（POST `/api/mail/sync/activity` 在前端 dist 存在时经 SPA GET catch-all 路径匹配返回 405，见 `src/mail_core/api/app.py:256,265`），随后断言被放宽而 AC 字面与生产行为均未改。这是危险模式中的弱化断言（在有失败记录后就地放宽），且测试名仍称 `return_404`。接口本身确已无 handler（GET 路径均有严格 404 断言），但 405 与 AC 字面不一致这一事实被测试掩盖，未来若 POST 路径回归为仅注册其他方法的残留路由，该用例仍会假绿。
- 建议：二选一并留痕：(a) 生产侧使已删保留前缀的 POST 返回 404，测试恢复严格 `== 404`；(b) 修订 AC-0006 字面为「不再暴露（404，SPA catch-all 下 POST 可为 405）」并在测试注释引用该修订。不得保留无依据的双接受。

### t0243_test_f0002 - SSE 端点 replay 分支覆盖随旧文件删除且无替代

- 严重度：important
- 锚点：AC-0005（「落后或重连时下发 `client.resync_hint` 触发恢复」）
- 位置：`src/mail_core/api/sse.py:120-177`（`_build_replay`）；被删 `tests/mail_core/test_sse_outbox.py`、`tests/mail_core/test_sse_medium_remaining.py`
- 问题：被删用例覆盖畸形/负数游标、畸形 Last-Event-ID、游标超前 head、gap 过大、replay 页满截断、账户过滤 replay。现行生产代码保留全部这些分支（`src/mail_core/api/sse.py:129-176`，reason 含 `epoch_mismatch`/`cursor_ahead`/`gap_too_large`/`replay_truncated`），但对当前 `tests/` 源码（排除 `__pycache__`）检索 `_build_replay` 及上述 reason 字符串为零命中。替代覆盖仅停在 dispatcher 层：环形落后 `fetch_since is None`（`tests/mail_core/test_t0243_single_process_unit.py:208`）、提交/回滚（`tests/mail_core/test_t0243_single_process_pg.py:191-192`）、队列满 hint（`tests/mail_core/test_medium_hardening.py:86-106`，且该用例相对基线还丢弃了 hint 后 close sentinel 断言，同文件 `:19` 的 `SSE_STREAM_CLOSE` import 已成孤儿）。端点生成器本身仅被 `tests/mail_core/test_sse_epoch_precheck_a271.py:62` 断言为 StreamingResponse 类型，body 帧从未被迭代断言。失败场景：任一 replay 分支回归（误发旧事件、漏发 hint、游标错位）无测试拦截，而前端恢复逻辑依赖这些 hint。
- 建议：恢复端点级用例并迁入新语义文件：以 TestClient 流式请求 `/api/events` 携带各形态 Last-Event-ID，断言首帧 reason 与 cursor；账户过滤 replay 至少一例。或以直调 `_build_replay` 的方式回迁并注明与基线用例等价。

### t0243_test_f0003 - 改密后立即切断在线 SSE 流无测试（策略明列场景失覆盖）

- 严重度：important
- 锚点：AC-0005；spec 上下文区测试策略「改密后 `session_epoch` 递增立即切断在线 SSE 流」
- 位置：`src/mail_core/realtime/dispatcher.py:317`（`close_session_streams`）；`src/mail_core/api/sse.py:291-292`（close sentinel 消费）
- 问题：被删 `tests/mail_core/test_sse_session_revocation.py`（6 例）与 `tests/mail_core/test_a13_session_revocation_multiprocess.py`（3 例）是该行为的原覆盖。现存用例仅覆盖连接前 epoch 预检 401（`tests/mail_core/test_sse_epoch_precheck_a271.py:27`）与 epoch 递增并发不丢步（`tests/mail_core/test_auth_epoch_concurrency.py:76-87`，其 gate 最终调用真实 `_close_local_session_streams`，但该用例未注册任何 SSE 订阅者，不断言队列收到 sentinel、订阅被移除或流终止）。对当前 `tests/` 源码检索 `close_session_streams` 为零命中。单进程模型下跨进程部分确属「有意不测」，但本进程立即切流是替代机制本身且仍在生产代码中，零覆盖成立。
- 建议：新增用例：订阅带 session_epoch 的队列或建立真实 SSE 流，触发 epoch 递增/`close_session_streams`，断言 sentinel 到达、订阅移除、流结束；api_key 订阅者不受影响一例。

### t0243_test_f0004 - backoff 合并保护用例被删且生产保护同步消失

- 严重度：important
- 锚点：行为缺陷（spec 范围「保留全部现有同步领域语义」）；失败场景：任务失败进入 backoff 后，同 dedupe_key 的新入队合并把 `run_after` 拉回当下，退避被绕过、失败提供方被立即重试
- 位置：`src/mail_core/sync/jobs.py:249-250,279-280`（合并无条件拉早 `run_after`）、`src/mail_core/sync/jobs.py:489`（`_backoff_until` 只写无读）；被删 `tests/mail_core/test_r4adopt_p28_a347.py`（4 例）
- 问题：基线 `enqueue_job` 经 `_merge_into_pending_job` 实现「合并不得唤醒 backoff 任务」（含无标记的遗留任务）与「非 backoff 任务可被唤醒」，a347 四例精确断言该语义及 `fail_job` 打 `_backoff_until` 标记。新代码删除该 helper 与 guard：两处合并路径均无条件 `run_after = target_run_after`（默认即当下）；全仓生产代码检索 `_backoff_until` 仅剩 `:489` 一处写入，无任何读取方，标记成孤儿。现存合并覆盖 `tests/mail_core/test_t090_coalescing_and_fencing.py:106` 只断言 target 合并与 lineage，不触 `run_after`；对当前 `tests/` 检索 `_backoff_until`/`_merge_into_pending_job` 为零命中。实施笔记以「已无对应生产模块/表」为由整体删除 59 个白盒文件，但 `enqueue_job`/`fail_job` 形态按其自述保留供调用方零改签名复用，与该理由不符。
- 建议：恢复合并 guard（失败尝试数>0 或 `_backoff_until` 在未来时不拉早 `run_after`，payload/priority 合并照常），并把 a347 四例语义回迁至新文件（如 `test_jobs_backoff.py`）；若确为有意语义变更，须取得规格依据并删除 `:489` 孤儿 stamp，不得以删测试代替变更论证。

### t0243_test_f0005 - 全栈 E2E 新 helper 读错节点，当前失败非 SSE 收敛失败、基线归因无产物支撑

- 严重度：important
- 锚点：AC-0007（全栈 E2E 全部通过）；AC-0005 的双页收敛证据
- 位置：`tests/e2e/full_stack.spec.ts:231-237`（`ariaValue` 取 scope 内首个 `[aria-label]` 后代）；`src/frontend/src/components/MessageList.tsx:519`（`.list-count` 内含总数与未读两个 RollingNumber）；`src/frontend/src/design-system/motion.tsx:52-55`（本 diff 新增的 aria-label span）
- 问题：`.scratch/e2e_artifacts/full_stack-*/error-context.md:15-22` 记录失败为 `Expected: 3 / Received: 4` 于 line 237（对 page1 `.list-count` 轮询未读计数）。同文件快照（`:79-82`）显示 `.list-count` 总数节点为「4」、未读节点为「3」，侧栏徽章亦为「3」，即未读值本身正确。helper 用 `.locator('[aria-label]').first()` 取 `.list-count` 的第一个后代节点，实际命中的是总数 RollingNumber，其 aria-label 为总数（4），只要夹具总数≠未读数该断言恒失败，与 SSE 投递无关。该 helper 与 motion.tsx 的 aria 改造均由本 diff 引入，故当前失败模式（新断言在点击标读前的初始计数阶段失败，双页收敛路径根本未执行到）与基线旧断言（NumberFlow 文本内容）不是同一失败模式。实施笔记称已在基线独立复现同败，但本工作区 `.scratch/` 仅保留本分支 trace/截图，主仓 `.scratch/e2e_artifacts/` 为空，无基线复跑产物（命令、commit、error-context）可供复验，归因停留在文字记录层。
- 建议：在本 task 内修复 helper（如定位未读节点本身——`.list-count` 内第二个 `[aria-label]` 或按邻近文案锚定），重跑全栈 E2E 至全绿后方可讨论 AC-0007 勾选；「基线同败」若要作为范围裁定依据，须补保留基线复跑产物（独立 worktree 的 commit、命令与 error-context 原件）。AC-0007 保持未勾的现状正确，但不应以基线归因把本 diff 引入的 helper 缺陷转嫁 t0245（见结论「系统性 follow-up」）。

### t0243_test_f0006 - 一步归档的超大/未知体积/拉取失败选择分支无测试

- 严重度：minor
- 锚点：AC-0003（「超大或临时失败邮件仍可通过 `POST /api/mail/messages/{id}/sync-body` 按需补拉」）
- 位置：`src/mail_core/sync/delta.py:66,471-515`（`INLINE_MIME_MAX_BYTES` 与 `_fetch_new_message_mimes`）
- 问题：现存 AC-0003 用例（`tests/mail_core/test_delta_archive_integration.py:91-168`）只覆盖小邮件一步落盘（`fetch_mime.call_count == 1`）；`sync-body` 补拉的 a293 系列（`tests/mail_core/test_on_demand_body_sync.py:82-335`）直接 seed `archive_pending` 等状态，绕过了 delta 侧选择逻辑。对当前 `tests/` 检索 `INLINE_MIME_MAX_BYTES` 为零命中。以下分支均无断言：`meta.size_bytes > 1 MiB` 不拉取且留待补拉、`size_bytes == 1 MiB` 边界、`size_bytes is None` 的处理、provider 拉取抛异常、provider 返回超长 MIME 被丢弃。
- 建议：补 delta 级 PG 用例：超大 meta 断言 `fetch_mime` 未调用且消息为待补拉状态，随后 `sync-body`/批处理补齐；边界与未知体积各一例，拉取异常一例。

### t0243_test_f0007 - 迁移用例 seed 类别不齐且降级无断言

- 严重度：minor
- 锚点：AC-0001（「已有账号、邮件、正文、附件、凭据、分组、白名单与未完成远端操作数据在迁移前后完整保留」）
- 位置：`tests/mail_core/test_t0243_single_process_pg.py:54-164`（`test_upgrade_from_30_table_snapshot_preserves_business_data`）
- 问题：spec 上下文区测试策略要求快照含账号、分组、邮件、正文、附件、Blob、未完成 `remote_operations`、白名单与旧 `threads`/`worker_jobs`/`outbox`/`recipient_addresses`。现用例 seed 了 accounts、folders、patrol、blobs、messages、links、archive_state、remote_image_allows、locations、remote_operations（`:64-125`），并断言 alias 承接、内联列、巡检搬运、未完成远端操作、17 表与零漂移；但未 seed `account_groups`/`message_bodies`/`attachments`/`credential_secrets`/`sync_checkpoints`/`sender_remote_image_allows` 行，亦无被删表数据行，断言区（`:132-161`）对上述类别的保数无证据。保留表本应不被迁移触碰，风险较低，故列 minor。另 downgrade 仅用作 seed 手段（`:62-63`），无降级后结构/数据断言，`finally` 直接回 upgrade（`:163-164`）。
- 建议：补 seed 分组、正文、附件、凭据、白名单各一行并断言升级后原样保留；downgrade 后断言 14 张已删表结构重现（数据可丢弃），或在用例注释中明示降级不保数据契约。

### t0243_test_f0008 - 错误截断断言由精确 500 弱化为 \<=500

- 严重度：minor
- 锚点：行为缺陷（危险模式·弱化断言，精度损失）；`tests/mail_core/test_jobs_backoff.py:64`
- 位置：`tests/mail_core/test_jobs_backoff.py:58-64`（`test_fail_job_permanent_when_attempts_exhausted`）
- 问题：基线断言为 `len(job.last_error) == 500`（输入 5000 字符），现弱化为 `is not None and len(...) <= 500`。生产截断上限（`_project_job_error`）相对基线未变，无语义变更依据记录在案。核心行为（不得存入超长错误）仍被验证，仅丢失对截断点精度的约束：若截断误设为远小于 500 的界限，该用例仍绿。
- 建议：恢复 `== 500`，或在用例注释中写明新投影语义（为何长度不再确定）。

## 结论

- 改测方向复核：有迁就实现一处（f0001：已有失败记录为 `405 == 404`，随后放宽断言）；E2E 一处为新引入的错误定位（f0005，非迁就实现但同样使该用例失去证明力）。其余迁移（`WorkerJob`→协调器快照、`OutboxEvent`→总线 `fetch_since`、`MessageArchiveState`→`messages.archive_state`、by-path 状态码语义更新、stats 精确字典键变化等）逐项核查为新语义等价替换，强断言保持（如 `test_delta_archive_integration.py:150` 的 `fetch_mime.call_count == 1`、`:161` 的 `completed == 0`），未见就地改预期凑绿。f0008 为精度级弱化，单列 minor。
- 危险模式扫描：未发现 `.skip`/`.only` 独占（仅 PG 环境门 `skipif`，与基线惯例一致）、恒真断言充当 AC 证据（`tests/mail_core/test_t0243_single_process_unit.py:72` 的 `assert Base.metadata is not None` 为附带断言，非 AC 证据）、注释掉断言、条件跳过弱化断言。新增 6 处 `# type: ignore`（`tests/mail_core/test_worker_loop.py:315,527`、`tests/mail_core/test_sync_background_lineage.py:248,283,345`、`tests/mail_core/test_r4adopt_p28_a148.py:44`）经调查为适配新签名/Optional 返回，运行时断言不跳过，且基线 `tests/` 已有 37 处同惯例，不降低行为覆盖，不出 finding。新增 timeout 均为新用例的 `wait_for`/`wait_idle` 边界，非放宽旧阈值。
- 删除复核：47 个删除文件共 254 个测试函数。与已删模块/表一一对应者（heartbeat/healthcheck/liveness、listener/outbox retention 与 publication、threading、system_metrics、旧 revision 迁移、多进程竞争 executor）属 spec 要求的整体删除，与「有意不测」一致，不出 finding；关键前提经核对成立：基线 `src/mail_core/db/alembic/versions/` 仅有 `20261204_0001` 一条 revision，startup/旧增量迁移类用例引用的对象在基线即不存在。存活生产逻辑丢失覆盖者为 f0002、f0003、f0004。
- 本轮新发现：8 条（important 5，minor 3）
- 未进表的提示：协调器单测以注入 executor 替身验证池本身的排序/串行（`tests/mail_core/test_t0243_single_process_unit.py:155,183`），属被测池的边界接缝而非 mock 被测逻辑，真实 handler 执行由 delta/PG 集成用例覆盖，不出 finding。AC-0007「基线同败」的裁定问题已进 f0005，不重复列于此处。
- 总体判断：FAIL —— 5 条 important 未解决，且 AC 复验含 TICK-VOID（AC-0005、AC-0006、AC-0007）。实现层主张（代码轴另行判定）与测试证据强度须分开看：本轴仅就测试可信度与覆盖给出结论。
- 系统性 follow-up：无新增。t0245 已存在并承接前端重构面；f0005 的 helper 缺陷由本 diff 引入，应在本 task 内修复，不转嫁 t0245。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。PG 存量迁移用例逐行核查断言 17 表、alias 承接、内联列、巡检搬运、未完成远端操作保留、重复索引消失、`verify_baseline_schema == []`（`tests/mail_core/test_t0243_single_process_pg.py:54-161`），两轮 PG junit 中该用例均通过；seed 类别缺口单列 f0007（minor）。
- AC-0002：TICK-VALID，re_verified。四级优先级顺序、同账号 `peak == 1`、跨账号不阻塞均有直接断言（`tests/mail_core/test_t0243_single_process_unit.py:127,166`），两轮 PG junit 全绿（除 f0001 单败）佐证。
- AC-0003：TICK-VALID，re_verified。`fetch_mime.call_count == 1`、正文落盘、批处理零续跑（`tests/mail_core/test_delta_archive_integration.py:150-168`）、`parse_error` 显式暴露（`tests/mail_core/test_archive_decode_failure.py:152,180`）、`sync-body` 补拉 a293 系列（`tests/mail_core/test_on_demand_body_sync.py:82-335`）；超大选择分支缺测单列 f0006（minor）。
- AC-0004：TICK-VALID，re_verified。重启恢复用例断言 fresh pool 启动后重入队 pending `remote_operation_push`（`tests/mail_core/test_t095_patrol_readiness.py:103-143`）；其余 Gmail 派生视图、三轴状态、换绑与健康语义由迁移后 PG 套件覆盖，两轮 junit（2173 passed 级别）除 f0001 外无失败。
- AC-0005：TICK-VOID，re_verified。提交后广播/回滚静默有 PG 用例（`tests/mail_core/test_t0243_single_process_pg.py:167`）、`/ready` 有行为用例（`tests/mail_core/test_api_health.py:49,110-138`），但端点 replay 全部分支与改密立即切流在删除旧用例后零覆盖（f0002、f0003），且现行 E2E 在初始计数阶段即失败、未执行到收敛断言（f0005），打勾证据不足。
- AC-0006：TICK-VOID，re_verified。死模块（`test_t0243_single_process_unit.py:75`）、HTML 单实现（`:104`）、OpenAPI 契约用例（`tests/mail_core/test_openapi_contract.py:32,44`）、reviewer 独立 tokenize 扫描 `src/mail_core` 同行分号挤压为 0，均成立；但已删 POST 接口的 404 字面在失败记录后放宽为 (404, 405)（f0001），证据不支持字面打勾。
- AC-0007：TICK-VOID，re_verified。task.md 未勾且字面未满足：全栈 E2E 7/8（`.scratch/e2e_artifacts/` 下 error-context 记录 Expected 3 / Received 4），PG 最终复跑在本评审时仍未完成（`.scratch/full_pg_final.log` 仅 7 行）；「基线同败」无保留产物可复验且当前失败模式为本 diff 引入的 helper 缺陷（f0005）。未勾状态正确，须待 E2E 全绿重跑后方可勾选。

coverage = 7/7

verdict: FAIL

## Round 2 (2026-12-13T06:04:53+08:00)

reviewed_scope: 9afd26aee29dc4d8

### Round-1 finding 复核

- t0243_test_f0001：已消除。SPA catch-all 改全方法 `api_route` 且对非 GET 以 `route.matches` 区分真实路由方法不符（405）与无路由匹配（404）（`src/mail_core/api/app.py:265-285`）；删除接口用例恢复严格 `== 404`（`tests/mail_core/test_t0243_single_process_pg.py:385-403`）；正例由既存 `POST /api/settings == 405`（`tests/mail_core/test_accounts_api_pg.py:108`）在当轮 PG 全量中通过佐证。
- t0243_test_f0002：已消除。补测时发现并已恢复重写中丢失的 `_retention_gap_plan`（`src/mail_core/api/sse.py:120-133`，Round-1 的潜伏 NameError 已修）；新增六例 replay（`tests/mail_core/test_t0243_single_process_unit.py:264,285,300,312,323,337`）以真实 dispatcher 替换 `get_dispatcher` 接缝直测生产 replay 逻辑，逐分支精确断言 reason/cursor/last_seq，含账户过滤；`test_medium_hardening` 恢复 close sentinel 断言（`tests/mail_core/test_medium_hardening.py:125`）。
- t0243_test_f0003：已消除。新增 `close_session_streams` 用例断言旧 epoch 订阅收到 `SSE_STREAM_CLOSE`、当前 epoch 与 api_key 订阅者不受扰、epoch 再递增切断当前会话（`tests/mail_core/test_t0243_single_process_unit.py:351-380`）；订阅移除由既存 `test_dispatcher_subs_cleanup.py:72` 覆盖且当轮 PG 全量通过。
- t0243_test_f0004：已消除。`_backoff_floor`/`_merge_into_pending_job` 已恢复并接入 jobs 两处合并（`src/mail_core/sync/jobs.py:149-175,354,381`）；coordinator 池合并同语义且 `merge_payload` 保留 `_backoff_until` 标记（`src/mail_core/sync/coordinator.py:81,96,215-230`）；a347 四例回迁加池级一例（`tests/mail_core/test_jobs_backoff.py:77,99,108,117,128`），断言含 payload 合并照常、标记保留、非 backoff 任务仍可唤醒。
- t0243_test_f0005：已消除。helper 改为精确读 `.list-count` 第二个 `[aria-label]`（未读节点）（`tests/e2e/full_stack.spec.ts:239-245`），与生产渲染顺序一致（总数在先、未读在后，`src/frontend/src/components/MessageList.tsx:519-525`）；`.scratch/e2e_r1fix.log` 记录全栈 8 passed / EXIT:0，含 AC-005 双页 SSE 收敛用例（3.1s）真实执行至收敛断言。
- t0243_test_f0006：已消除。单测四例（`tests/mail_core/test_t0243_single_process_unit.py:446,455,468,482`）覆盖超大 meta 不拉取、恰 1MiB 边界、未知体积、拉取异常隔离、超长原始 MIME 丢弃、已存在跳过；PG 用例覆盖超大信 delta 期 `fetch==0` 留 pending、批处理补拉后 `fetch==1` 且 complete（`tests/mail_core/test_delta_archive_integration.py:196-264`）。
- t0243_test_f0007：已消除。种子补分组/正文/附件/凭据/checkpoint/发件人白名单及已删表数据行（`tests/mail_core/test_t0243_single_process_pg.py:141-215`），升级断言含六类保数（`:261-302`）；downgrade 断言 14 表重现、旧列回归/新列消失、保留表正文往返（`:303-337`）。
- t0243_test_f0008：已消除。恢复精确断言 `len(job.last_error) == 500`（`tests/mail_core/test_jobs_backoff.py:71`）。

### 本轮新发现

- 本轮新发现：0 条（important 0，minor 0）
- 改测方向复核：无迁就实现的改测。f0001 以修生产行为回应失败记录（非放宽断言）；新增 replay/one-step/backoff 用例均以真实生产逻辑加边界替身（dispatcher 接缝、provider fetch、session 工厂），断言为精确等值（reason 列表、calls 列表、fetch 计数、run_after），未发现 mock 被测逻辑、恒真断言、`.skip`/`.only`、新增条件跳过。本轮 diff 新增行危险模式复扫：`assert True`/`expect(true)` 0 处、`in (404, 405)` 新增 0 处；新增 `# type: ignore` 仅回迁 a347 时的两处既存同形标注（`tests/mail_core/test_jobs_backoff.py` 的 `fail_job(_FakeSession(), ...)`），运行时断言完整，维持 Round-1 调查结论。
- 未进表的提示：(1) `tests/mail_core/test_sync_mode_policy.py:171-172` 的 `in (404, 405)` 双接受在基线即存在且本轮 diff 未触碰该用例，对象为遗留同步接口而非 AC-0006 六接口，出 scope 不列 finding。(2) 当轮 PG 全量（2191 passed，`.scratch/full_pg_r1fix.log` EXIT:0，junit 含全部新增用例且 failures 为空）执行于格式化之前，格式化后以定向 PG 4 例（`.scratch/test_runs/c95bf1e21f094443a4cc46c2792c29e4`，恰为 delta 超大例与 t0243 PG 三例）与全栈 E2E 复核；格式化为 ruff 机械变换且实施方已在实施笔记披露该时序。(3) unit 1515 与前端 701/tsc/lint 无保留日志产物，其当轮真实性依赖实施侧记录，故 AC-0007 标 trust_prior（见下）。
- 总体判断：Round-1 八条 finding 全部经 diff 与当轮执行证据独立核验已消除，本轮无新 blocking 或 minor finding。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。迁移用例现含六类保留种子与已删表数据行，升级断言保数、降级断言 14 表与列往返（`tests/mail_core/test_t0243_single_process_pg.py:57-340`），当轮 PG junit 中该用例通过。
- AC-0002：TICK-VALID，re_verified。优先级/串行/跨账号隔离用例保持强断言（`tests/mail_core/test_t0243_single_process_unit.py:127,166`），backoff 合并保护恢复且有回迁用例（`tests/mail_core/test_jobs_backoff.py:77-152`），当轮 PG junit 无失败。
- AC-0003：TICK-VALID，re_verified。一步归档 `fetch==1`、超大信 delta 期零拉取留 pending 后批处理补齐（`tests/mail_core/test_delta_archive_integration.py:150,196-264`），选择分支单测补齐边界/未知/异常/超长（`tests/mail_core/test_t0243_single_process_unit.py:446-487`），`parse_error` 与 `sync-body` 路径保持既有覆盖。
- AC-0004：TICK-VALID，re_verified。重启恢复重入队（`tests/mail_core/test_t095_patrol_readiness.py:103-143`）与恢复扫描失败告警重试用例（`tests/mail_core/test_t0243_single_process_unit.py:490-540`）在当轮 PG junit 中通过，其余派生视图/三轴/健康语义随全量 2191 passed 覆盖。
- AC-0005：TICK-VALID，re_verified。replay 六分支（初始/畸形错 epoch/cursor_ahead/retention_gap/gap_too_large/replay_truncated/账户过滤）与 close sentinel、改密切流均有直接断言（`tests/mail_core/test_t0243_single_process_unit.py:264-380`、`tests/mail_core/test_medium_hardening.py:125`）；提交后广播/回滚静默与 `/ready` 用例保持；全栈 E2E 双页收敛真实通过（`.scratch/e2e_r1fix.log` 8 passed）。
- AC-0006：TICK-VALID，re_verified。六接口严格 `== 404` 且真实路由方法不符仍为 405 有正例覆盖（`tests/mail_core/test_t0243_single_process_pg.py:385-403`、`tests/mail_core/test_accounts_api_pg.py:108`）；死模块/HTML 单实现/OpenAPI 契约用例保持，reviewer 复跑 tokenize 扫描 `src/mail_core` 同行分号挤压仍为 0。
- AC-0007：TICK-VALID，trust_prior。后端 PG 当轮证据已独立核对：`.scratch/full_pg_r1fix.log` 2191 passed/1 skipped（`/dev/shm` 跨卷备份例环境跳过）EXIT:0 且 junit failures 为空、含全部修复新增用例；全栈 E2E `.scratch/e2e_r1fix.log` 8 passed EXIT:0。前端 unit/tsc/build/lint 与 unit 1515 的当轮日志未保留随交付，依赖实施侧记录（前端应用代码本轮未改，E2E 已对构建产物真实服务验证），故标 trust_prior。

coverage = 6/7

verdict: PASS
