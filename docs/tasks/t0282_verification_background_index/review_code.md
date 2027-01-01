# Task review t0282（reviewer_focus: 代码）

- task：`t0282_verification_background_index`
- spec：`docs/tasks/t0282_verification_background_index/task.md`
- diff_anchor：`8dddfcf819c9700e9b3307533d58aec16b935420`
- target：`git diff 8dddfcf819c9700e9b3307533d58aec16b935420`
- round：1
- reviewed_at：2027-01-01T19:31:07+08:00

reviewed_scope: 0d9e696002bcb35a

## Findings

### t0282_code_f0001 - 正文归档补齐事件未使验证码查询失效，打开目录时新识别验证码不会自动出现

- 严重度：important
- 锚点：AC-0005（保持目录打开，新识别的验证码自动出现）
- 位置：`src/frontend/src/hooks/useMailCoreRealtime.ts:96-106`、`src/mail_core/blobs/archive.py:575-585`、`src/mail_core/blobs/archive.py:1074-1083`
- 问题：后台 `archive_mime_batch` 补齐正文后，`archive_message_mime` 只发布 `archive.progress`（载荷含 `message_id/message_ids`、`state=archive_complete`）或批次汇总 `archive.progress`，不发布 `message.upserted`；`createThrottledInvalidator.handleEvent` 只对 `message.removed`、`message.upserted`、`account.updated`、`client.resync_hint` 和带 `reconcile_deleted > 0` 的 `folder.stats_updated` 设置 `invalidateVerification`，`archive.*` 仅进入详情失效集合。DB 触发器已把 `has_code` 置 NULL 并设 `code_dirty=TRUE`，Worker 随后会识别出新验证码；但已打开的 `CodeFolder` 因缓存页 `indexing=false` 停止 500ms 轮询，又收不到验证码失效，界面停留在“暂无验证码”或旧结果，直到用户手动刷新/切换目录。反向场景：旧候选已存在、正文补齐或移除后新结果不同，打开中的目录同样不会自动更新。测试只覆盖 `indexing=true` 轮询与新信失效路径，未覆盖该事件链。
- 建议：将 `archive.progress` / `archive.completed`（至少带 `message_ids` 或 `state=archive_complete` 的归档事件）纳入验证码失效触发，先 `cancelQueries` 再 `invalidateQueries`；或由后端在正文写入/索引结果变化时补发验证码相关失效事件。补一条“目录已打开且 indexing=false 时正文补齐后自动出现新码”的测试。

### t0282_code_f0002 - 远端目录失效事件缺少 reconcile_deleted，验证码缓存不失效

- 严重度：important
- 锚点：AC-0006（位置失效后目录更新时剔除对应记录）
- 位置：`src/frontend/src/hooks/useMailCoreRealtime.ts:101-103`、`src/mail_core/sync/engine.py:354-359`
- 问题：远端文件夹消失时，后端把 `Folder.remote_state` 置为 `missing` 并只发布 `folder.stats_updated`，载荷为 `{"folder_id": ...}`（无 `reconcile_deleted` 字段）。前端失效条件要求 `Number(reconcile_deleted) > 0`，因此该事件不会设置 `invalidateVerification`，也不会取消在途查询或重新拉取。此时 `active_folder_clause()` 已排除该目录、后端查询会剔除记录，但保持打开的验证码目录不会刷新，来自失效位置的旧记录持续可见；`tests/` 也未覆盖此路径。相邻路径还有：`delete_account`（`src/mail_core/accounts/service.py:275-300`）不发布实时事件，前端 `SettingsModal.deleteAccount`（`src/frontend/src/components/SettingsModal.tsx:316-324`）只使 `accounts` 失效，未清除验证码缓存。
- 建议：让后端在目录置 missing 时发出带明确标记的事件（或前端对目录级失效事件统一触发验证码取消+失效），并同步处理账号删除对验证码缓存的清理；补对应前端/后端断言。

### t0282_code_f0003 - 非激活期间验证码缓存只标脏不清除，切回时先展示已删除/停用记录

- 严重度：minor
- 锚点：AC-0006（删除/位置失效/账号停用剔除记录；迟到响应不得恢复旧记录）
- 位置：`src/frontend/src/components/verification_codes.tsx:82-85`、`src/frontend/src/hooks/useMailCoreRealtime.ts:47-56`
- 问题：`CodeFolder` 固定 `gcTime: Infinity` 以支持切换目录立即显示缓存，但删除/停用事件到达时若目录未激活（用户在普通目录或设置页），`invalidateQueries` 只把查询标记为 stale，不触发重新拉取也不清除 `data`；返回目录时 `useInfiniteQuery` 立即渲染旧 pages，在刷新响应返回前已删除记录或已停用账号的记录仍可见。现有测试只验证激活态取消在途查询与正常有有效记录时的缓存显示。这里的旧记录不是迟到响应恢复，但在慢刷新场景下形成用户可见的“已删除记录重新出现”。
- 建议：删除/位置失效/账号停用事件在使缓存失效的同时按 message_id/account 过滤或 `removeQueries` 清除已失效 pages（保留无删除事件时的跨目录有效缓存），或引入失效 epoch 阻止旧页在刷新完成前渲染。

### t0282_code_f0004 - 不合格待索引邮件滞留部分索引，后台轮询与目录查询反复扫描

- 严重度：minor
- 锚点：行为缺陷（性能/资源，无 AC 直接对应）
- 位置：`src/mail_core/mail/application/verification_codes.py:106-119`、`src/mail_core/mail/application/verification_codes.py:140-142`、`src/mail_core/db/alembic/versions/20270101_0008_verification_priority.py:34-40`、`src/mail_core/worker/main.py:582-592`
- 问题：`index_pending`/`has_pending` 过滤启用账号与有效位置，但部分索引谓词只有 `has_code IS NULL` 且索引列不含 `account_id`。停用账号、仅废纸篓或已失效目录中的邮件 `has_code` 永远为 NULL，会永久留在 `ix_messages_codes_pending` 中。`code_page` 每次读取（indexing 时前端 500ms 轮询）执行 `has_pending`，Worker 空闲每秒执行 `_pending_query`；当不合格待索引行积累时，无待办场景也需按索引扫描并过滤全部不合格行，数据库负载随历史积压线性增长。规格要求停用账号与不可展示位置不消耗批次，但未处理这些行留在索引中的副作用。
- 建议：将不合格待索引邮件从部分索引排除（例如在 messages 上维护索引资格标记并由账号/目录/位置变更触发器维护，或定期清理），或为 `has_pending`/Worker 提供轻量待办状态/计数，避免全量扫描。

### t0282_code_f0005 - 后台索引线程持续失败时固定 1 秒重试并持续输出错误日志

- 严重度：minor
- 锚点：行为缺陷（健壮性/可观测，无 AC 直接对应）
- 位置：`src/mail_core/worker/main.py:582-592`
- 问题：`run_index_batch` 抛异常（数据库不可达、连接池耗尽等）时捕获后置 `processed=0`，随后 `stop_event.wait(1.0)` 立即重试，无退避、无失败计数、无日志降频；持续故障期间每秒写一条 `log.error` 并每秒发起一次连接尝试，日志刷屏且比其他后台失败路径更激进。
- 建议：异常路径使用指数退避（上限封顶）与日志限频/聚合，并保留错误摘要上下文。

## 结论

- 本轮新发现：5 条（2 条 important、3 条 minor）
- 未进表的提示：文件过大命中项——`src/frontend/src/components/Sidebar.tsx` 1220 行（净增约 27 行，超实现源码 800 行阈值）、`src/mail_core/worker/main.py` 807 行（净增 32 行，超 800 行阈值）、`src/frontend/src/design-system/components.css` 2037 行（净增 65 行，超实现源码 800 行阈值）、`src/frontend/src/components/Sidebar.test.tsx` 1544 行（净增 51 行，超测试源码 1200 行阈值）；复杂度提示——`src/frontend/src/hooks/useMailCoreRealtime.ts` 的 `handleEvent` 圈复杂度已超过 15 且本 task 新增 `invalidateVerification` 多分支条件，`flush` 约 10，建议后续拆分事件分类与失效执行；范围外观察：`src/frontend/src/components/code_folder.test.tsx` 与 `src/frontend/src/app.sessionCache.test.tsx` 共享全局 queryClient 且新增用例后未重置验证码缓存，存在跨用例缓存污染风险（测试层，仅提示）。
- 总体判断：存在 2 条未解决的 important finding（验证码目录失效事件覆盖缺口导致 AC-0005、AC-0006 语义未完全满足），判 FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/Sidebar.tsx:976-1007` 在 allAccounts 下渲染唯一 SB25/SB26，沿用 `.tree-category-heading` + `.tree-disclosure-slot` 与 SB13 同构，Upload/Keyboard 图标独立且移除顶部 `.settings-button`；`src/frontend/src/components/Sidebar.test.tsx:1493-1544` 与 `tests/e2e/sidebar_tree.spec.ts:675-749` 断言折叠、独占选中、图标差异及桌面/375px 几何对齐。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/store/mailStore.ts:123-135` 的 `openCodes/openOutbox` 共用 `navigationReset` 互斥，`src/frontend/src/components/Sidebar.tsx:638` 分类激活条件排除本地目录；`Sidebar.test.tsx:1520-1538` 断言唯一 active 且仅 GET；发件箱组件与详情返回逻辑未改。
- AC-0003：TICK-VALID，re_verified。`src/mail_core/worker/main.py:578-592,736-745` 启动独立索引线程；`src/mail_core/mail/application/verification_codes.py:106-153` 按启用账号有效位置筛选、按 `code_dirty DESC, sort_time DESC, id DESC` 排序并 `FOR UPDATE SKIP LOCKED` 分批提交；`20270101_0008` 触发器在标题/摘要/正文变更时使旧标记失效并设 `code_dirty`；`tests/mail_core/test_verification_codes.py` 覆盖优先级、重启续跑与正文变更（前端展示事件缺口单列 f0001）。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/api/mail.py:736-748` 改为只读 session；`code_page` 以 `has_pending` 只读判断，不再推进 `_index_batch`；`verification_codes.py:97-111,156-185` 过滤启用账号与 inbox/archive/other/junk 有效位置并按 `sort_time/id` 稳定分页，测试断言无 `is_read`/`RemoteOperation` 变更。
- AC-0005：TICK-VOID，re_verified。缓存复用、`indexing` 轮询、刷新/重试/翻页均实现，但正文归档补齐只发布 `archive.progress`，`useMailCoreRealtime.ts:96-106` 未使验证码查询失效，目录保持打开时新识别验证码不会自动出现（f0001）。
- AC-0006：TICK-VOID，re_verified。删除/停用事件已取消在途查询并失效，但不落盘明文与登录清缓存已核实；远端目录失效只发布无 `reconcile_deleted` 的 `folder.stats_updated`（f0002），且非激活缓存只标脏保留旧记录（f0003）。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:32-60,121-134` 默认遮码显示复制按钮，揭示后 `.code-candidates` 位于首行含大号等宽数字及复制图标；`src/frontend/src/design-system/components.css:1964-2037` 保障不截断/不挤压；e2e 校验字体大小/字重/等宽与窄屏几何，`mailStore.ts` 的 `merge` 在刷新时强制 `hideCodes: true`。
- AC-0008：TICK-VALID，re_verified。`verification_codes.tsx:38-58,86-99` 按候选复制原字符串（保留前导零）、反馈就近渲染且隐藏态失败不回显数字，原信入口只调用 `/locate` 且不写剪贴板；单测与 e2e 断言复制值、失败提示与剪贴板 sentinel 不变。

coverage = 8 / 8

verdict: FAIL

## Round 2 (2027-01-01T20:19:24+08:00)

reviewed_scope: 77ca63e70ef44a4f

## Findings

### t0282_code_f0006 - 对账删除与归档批次事件按整目录/整批清理验证码缓存，误剔除仍有效记录

- 严重度：minor
- 锚点：行为缺陷（缓存过滤范围过宽，非激活缓存丢失仍有效记录）
- 位置：`src/frontend/src/hooks/useMailCoreRealtime.ts:68-80`、`src/frontend/src/hooks/useMailCoreRealtime.ts:96-105`、`src/mail_core/sync/reconcile.py:268-281`、`src/mail_core/blobs/archive.py:1073-1082`
- 问题：`folder.stats_updated` 带 `reconcile_deleted > 0` 时后端只发 `{folder_id, reconcile_deleted}`（累计值，无法定位具体消息，且对 `affected` 中每个目录都发），前端把该 `folder_id` 加入 `removedFolders` 并删除所有仅剩该位置资格的缓存记录，同目录仍存在且未被删除的记录也被从缓存剔除；`archive.progress` 批次汇总 `{completed > 0, failed, message_ids: 全部候选}` 被 `archiveAdvanced` 判为进展，把失败或未完成归档的候选一并加入 `removedIds`。用户在普通目录时这两种事件会先重写缓存，若随后返回验证码目录且刷新响应慢/失败，仍有效记录不会立即显示（空列表或缺少条目），与 AC-0005 会话内缓存即时可见存在边界差距；目录激活时则表现为记录短暂消失直到重取返回。
- 建议：`reconcile._apply_delete_batch` 对失去位置但未删除的消息补发 `message.upserted`（与 `src/mail_core/sync/delta.py:360-369` 一致），前端将 `reconcile_deleted > 0` 仅作为失效触发，不再按目录整批裁剪；归档批次汇总仅在 `state=archive_complete` 或逐条完成事件上按 `message_id` 裁剪，批次汇总只触发失效重取。补一条“非激活缓存 + 对账删除事件 + 慢刷新仍立即显示未受影响记录”的用例。

## 结论

- 前轮 finding 复核：
    - `t0282_code_f0001`：已消除。`src/frontend/src/hooks/useMailCoreRealtime.ts:46-55` 将 `archive.progress`/`archive.completed` 的 `state=archive_complete` 或 `completed > 0` 纳入验证码失效，`:68-70` 按 `message_id` 清理旧候选缓存，`:130-141` 先过滤缓存再 `cancelQueries`→`invalidateQueries`；`src/mail_core/blobs/archive.py:574-584` 确认完成载荷含 `message_id/message_ids`，`20270101_0008` 触发器在正文写入时重置 `has_code`/`code_dirty`，重取后 `indexing=true` 驱动 500ms 轮询直到新码出现；`src/frontend/src/components/code_folder.test.tsx:142-161` 覆盖打开目录收到归档完成事件后新码自动出现。
    - `t0282_code_f0002`：已消除。`src/mail_core/sync/engine.py:352-360` 在目录置 missing 时补 `folder_removed: true`；`src/mail_core/mail/application/accounts.py:330-339` 删除账号补发 `account.updated {account_id, deleted:true}`，`:363-370` 启停更新补 `account_id`；前端 `src/frontend/src/hooks/useMailCoreRealtime.ts:71-80,96-105` 按账号/目录清理缓存并取消在途查询；`src/frontend/src/components/SettingsModal.tsx:323` 删除账户时 `removeQueries`，`src/frontend/src/App.tsx:141,188` 在未授权与重新登录清空缓存；`tests/mail_core/test_verification_codes.py:478-500` 与 `src/frontend/src/hooks/useMailCoreRealtime.test.ts:138-210` 断言事件、缓存过滤与取消顺序。
    - `t0282_code_f0003`：已消除。失效事件在非激活态也会先按 `message_id`/`account_id`/`folder_id` 过滤缓存页（`src/frontend/src/hooks/useMailCoreRealtime.ts:56-116,130-141`），再取消在途查询；`src/frontend/src/components/verification_codes.tsx:78-82` 回填前 `throwIfAborted`，`:86` 的 `gcTime: Infinity, staleTime: 0` 保留有效缓存并在返回时后台刷新；`code_folder.test.tsx:104-140` 断言取消后迟到响应不恢复已删除记录。已核对当前 `@tanstack/query-core` 5.106.0：`setQueriesData`（manual setData）会同步刷新 `#revertState`，随后 `cancelQueries` 默认 `revert: true` 不会回滚过滤结果。
    - `t0282_code_f0004`：同意遗留。`docs/tasks/t0288_code_index_ineligible_backlog/task.md` 已登记草稿，`progress.md` 处置表指向 `t0288`。
    - `t0282_code_f0005`：已消除。`src/mail_core/worker/main.py:574-601` 异常路径改为封顶指数退避（1s→60s），仅首败及每 10 次失败记录一次 `safe_error` 日志，不再固定 1 秒重试刷屏。
- 本轮新发现：1 条（minor）。
- 未进表的提示：文件过大命中项——`src/frontend/src/components/Sidebar.tsx` 1220 行（净增 27，基线 1193）、`src/mail_core/worker/main.py` 815 行（净增 40，基线 775）、`src/frontend/src/design-system/components.css` 2037 行（净增 65，基线 1972）、`src/frontend/src/components/Sidebar.test.tsx` 1545 行（净增 52，基线 1493）、`src/frontend/src/components/SettingsModal.tsx` 997 行（本 task 净增 1 行）；复杂度提示——新增 `filterVerificationCache`（`src/frontend/src/hooks/useMailCoreRealtime.ts:56-116`）圈复杂度约 24，`handleEvent`（`:179-226`）仍超过 15 且本轮新增分支，建议后续拆分过滤规则与事件分发；范围外观察——系统自动停用路径 `mark_credential_invalid`（`src/mail_core/accounts/health.py:84-114`，调用点 `src/mail_core/blobs/archive.py:977,1007`、`src/mail_core/sync/idle_watcher.py:224`、`src/mail_core/sync/patrol.py:293`、`src/mail_core/worker/handlers.py:163`、`src/mail_core/worker/main.py:489`）把 `sync_enabled` 置 false 但未发 `account.updated`，已打开的验证码目录不会自动触发刷新（查询侧仍按 `sync_enabled` 过滤，刷新即剔除），建议后续统一补事件；`src/frontend/src/components/code_folder.test.tsx` 新用例共享全局 `queryClient` 且未逐例清理（测试层既有提示）。
- 总体判断：前轮 2 条 important 与 2 条 minor 均已消除，`t0282_code_f0004` 已由 `t0288` 跟踪；仅余 1 条 minor 边界缓存过滤问题，不阻断 AC，判 PASS。
- 系统性 follow-up：建议新增草稿 task「收窄验证码缓存按目录与批次的过滤范围」，slug `narrow_verification_cache_pruning`（非阻断）；`t0282_code_f0004` 已由 `t0288` 跟踪。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/Sidebar.tsx:978-1004` 在 allAccounts 下渲染唯一 SB25/SB26，使用 `.tree-category-heading` + `.tree-disclosure-slot` 与 SB13 同构，Upload/Keyboard 图标独立并移除顶部 `.settings-button`；`src/frontend/src/components/Sidebar.test.tsx:1494-1544` 与 `tests/e2e/sidebar_tree.spec.ts:676-752` 校验 1200/375 视口几何对齐、图标互异、折叠与独占选中，`.scratch/e2e_t0282/stub_e2e.log` 24 passed。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/store/mailStore.ts:132-135` 的 `openCodes/openOutbox` 共用 `navigationReset` 互斥，`src/frontend/src/components/Sidebar.tsx:638,655,748,978,992` 分类激活排除本地目录；`Sidebar.test.tsx:1526-1541` 与 `tests/e2e/sidebar_tree.spec.ts:732-740` 断言唯一 active 且仅 GET；`tests/e2e/full_stack.spec.ts:735-770`（`.scratch/e2e_t0282/full_stack.log` 第 10 条）覆盖本地发件箱查看、续写与详情返回，`src/frontend/src/components/local_outbox.tsx` 未改动。
- AC-0003：TICK-VALID，re_verified。`src/mail_core/worker/main.py:579-601,745-751,801-802` 启动并停止独立索引线程；`src/mail_core/mail/application/verification_codes.py:97-153` 按启用账号有效位置筛选、按 `code_dirty DESC, sort_time DESC, id DESC` 排序并 `FOR UPDATE SKIP LOCKED` 分批提交；`src/mail_core/db/alembic/versions/20270101_0008_verification_priority.py:18-31` 触发器在标题/摘要/正文变更时使旧标记失效并设 `code_dirty`；`tests/mail_core/test_verification_codes.py:195-293,297-359,363-392,394-476` 覆盖优先级、重启续跑、标题/摘要/正文变更与删除失效及日志无明文；`tests/e2e/full_stack.spec.ts:828-833` 证明未打开目录时 Worker 已完成识别（`.scratch/e2e_t0282/full_stack.log` 17 passed、`backend_tests.log` 36 passed）。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/api/mail.py:736-746` 改为只读 session，`code_page` 以 `has_pending` 只读判断、不再推进索引（`src/mail_core/mail/application/verification_codes.py:140-162`）；`:97-111,156-185` 过滤启用账号与 inbox/archive/other/junk 有效位置并按 `sort_time/id` 稳定分页；`tests/mail_core/test_verification_codes.py:120-193,195-293` 断言无 `is_read`/`RemoteOperation` 写入、混合位置去重、独立来信与倒序分页。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:74-89,105-142` 以 `indexing` 驱动提示与轮询、提供刷新/重试/加载更早记录；`:86` 的 `gcTime: Infinity, staleTime: 0` 与 `src/frontend/src/hooks/useMailCoreRealtime.ts:46-55,125-141` 协作实现目录打开时自动出现新码与切回立即展示缓存；`src/frontend/src/components/code_folder.test.tsx:83-102,104-140,142-161,163-181` 覆盖已整理无提示、缓存即时复用、迟到响应防护与归档补齐后自动出现；`.scratch/e2e_t0282/full_stack.log` 17 passed、`stub_e2e.log` 24 passed（仅余 f0006 描述的边界过滤问题）。
- AC-0006：TICK-VALID，re_verified。删除/位置失效/账号停用事件经 `src/frontend/src/hooks/useMailCoreRealtime.ts:56-116,125-141` 先按 `message_id`/`account_id`/`folder_id` 清理缓存再取消并失效，`src/frontend/src/components/verification_codes.tsx:78-82` 阻止迟到响应回填；`src/mail_core/mail/application/verification_codes.py:97-111,156-162` 查询侧排除停用账号与失效位置；`src/frontend/src/App.tsx:141,188`、`src/frontend/src/components/SettingsModal.tsx:323`、`src/frontend/src/app.sessionCache.test.tsx:26-42` 覆盖退出/未授权/重新登录清缓存；`tests/mail_core/test_verification_codes.py:394-476` 断言消息表无明文列、日志无明文，`.scratch/e2e_t0282/api_bf0d66dcb501.log` 与 `worker_bf0d66dcb501.log` 无明文验证码且 0 error。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:32-60,117,129-137` 默认遮码突出复制按钮、揭示后 `.code-candidates` 位于首行展示等宽数字与复制图标；`src/frontend/src/design-system/components.css:1957-2037` 保障不截断不挤压；`tests/e2e/sidebar_tree.spec.ts:754-860` 校验相对来源字号、WCAG 对比度与深色/选中态/360px 窄屏完整可见，`tests/e2e/full_stack.spec.ts:848-873` 校验字号/字重/等宽及刷新恢复遮码（`src/frontend/src/store/mailStore.ts:185` 强制 `hideCodes: true`）。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:37-58,90-103,129-137` 按候选复制原字符串（保留前导零）、反馈就近渲染且隐藏态失败仅显示“复制失败”，原信入口只调用 `/locate` 不写剪贴板；`src/frontend/src/components/code_folder.test.tsx:16-39,41-81` 与 `tests/e2e/full_stack.spec.ts:844-866` 校验多码分别复制、真实剪贴板值与 sentinel 不变；`tests/e2e/message_navigation.spec.ts:116-145` 覆盖原信沿用图片拦截且不标记已读。

coverage = 8 / 8

verdict: PASS

## Round 3 (2027-01-01T20:41:05+08:00)

reviewed_scope: c2e7de0988533c4b

## Findings

本轮新发现：0 条（零 finding，无 `t0282_code_f0007`）。

## 结论

- 前轮 finding 复核：
    - `t0282_code_f0001`：已消除并保持修复。`src/frontend/src/hooks/useMailCoreRealtime.ts:42-55` 将 `archive.progress`/`archive.completed` 的 `state=archive_complete` 或 `completed > 0` 纳入验证码失效，`:68-70` 仅按逐条完成事件中的 `message_id` 清理旧候选缓存，`:130-141` 先过滤缓存再 `cancelQueries`→`invalidateQueries`；`src/mail_core/blobs/archive.py:575-585,1073-1082` 载荷确认完成事件含 `message_id/message_ids`、批次汇总不含 `state`；`src/mail_core/db/alembic/versions/20270101_0008_verification_priority.py:18-31` 触发器在标题/摘要/正文变更或移除时重置标记；`src/frontend/src/components/code_folder.test.tsx:143-162` 覆盖打开目录收到归档完成事件后新码自动出现。
    - `t0282_code_f0002`：已消除并保持修复。`src/mail_core/sync/engine.py:352-360` 目录置 missing 时补 `folder_removed: true`；`src/mail_core/mail/application/accounts.py:330-339,364-370` 删除账号补 `account.updated {account_id, deleted: true}`、启停更新补 `account_id`；`src/mail_core/accounts/health.py:51-59,95-151` 自动停用与重新启用凭据路径补发 `account.updated {account_id, sync_enabled}`；`src/frontend/src/hooks/useMailCoreRealtime.ts:71-80,96-105,130-141` 按账号/目录过滤缓存并取消在途查询；`src/frontend/src/App.tsx:141,188`、`src/frontend/src/components/SettingsModal.tsx:323` 处理会话切换与删除账号清缓存；`src/frontend/src/hooks/useMailCoreRealtime.test.ts:138-226`、`tests/mail_core/test_verification_codes.py:489-513` 与 `tests/mail_core/test_account_health_state_machine.py:206-225` 覆盖事件与过滤。
    - `t0282_code_f0003`：已消除并保持修复。`src/frontend/src/hooks/useMailCoreRealtime.ts:56-116,130-141` 在非激活态也先按 `message_id`/`account_id`/`folder_id` 过滤缓存页再取消在途查询；`src/frontend/src/components/verification_codes.tsx:78-82,86` 以 `throwIfAborted` 拒绝迟到回填并保留会话缓存；`src/frontend/src/components/code_folder.test.tsx:105-141` 断言取消后迟到响应不恢复已删除记录。
    - `t0282_code_f0004`：同意遗留。`docs/tasks/t0288_code_index_ineligible_backlog/task.md` 与 `progress.md` 已登记草稿并由 `t0282` 处置表指向 `t0288`；当前 `src/mail_core/mail/application/verification_codes.py:106-119` 与 `src/mail_core/db/alembic/versions/20270101_0008_verification_priority.py:34-40` 未改变该性能设计，按遗留规则不计本轮 blocker。
    - `t0282_code_f0005`：已消除并保持修复。`src/mail_core/worker/main.py:574-600` 异常路径保持封顶指数退避（1s→60s）与首败/每 10 次失败日志限频，未出现回归。
    - `t0282_code_f0006`：已消除。`src/frontend/src/hooks/useMailCoreRealtime.ts:68-70` 归档批次汇总因无 `state=archive_complete` 不再按整批裁剪，仅逐条完成事件按 `message_id` 裁剪；`:76-80` 仅 `folder_removed === true` 进入目录过滤集合，`:54` 的 `reconcile_deleted > 0` 只触发失效重取；`:96-105` 按位置角色保留仍有效记录并裁剪移除位置；`src/frontend/src/hooks/useMailCoreRealtime.test.ts:129-208` 断言对账删除与归档批次不误裁剪、逐条完成精确裁剪，`:210-226` 断言取消先于失效。
- 本轮新发现：0 条
- 证据核查：Round 3 源码修改最晚时间 20:22，`.scratch/e2e_t0282/` 日志均晚于修改——`frontend_tests.log` 77 文件 773 passed、`frontend_css_check.log` CSS/布局检查通过、`frontend_tsc.log` tsc 通过、`backend_tests_round3.log` 92 passed、`stub_e2e.log` 24 passed、`full_stack.log` 17 passed；`api_8cc01a36a44d.log` 与 `worker_8cc01a36a44d.log` 0 ERROR/Traceback 且无验证码明文；`progress.md` Round 2 处置表对 f0006 标注与代码一致。
- 未进表的提示：文件过大命中项——`src/frontend/src/components/Sidebar.tsx` 1220 行（净增 27，基线 1193，超实现源码 800 行阈值）、`src/mail_core/worker/main.py` 815 行（净增 40，基线 775，超 800 行阈值）、`src/frontend/src/design-system/components.css` 2037 行（净增 65，基线 1972，超 800 行阈值）、`src/frontend/src/components/Sidebar.test.tsx` 1546 行（净增 53，基线 1493，超测试源码 1200 行阈值）、`src/frontend/src/components/SettingsModal.tsx` 997 行（净增 1，基线 996）；复杂度提示——`src/frontend/src/hooks/useMailCoreRealtime.ts:56-116` 的 `filterVerificationCache` 圈复杂度仍高于 15，`:179-226` 的 `handleEvent` 仍高于 15，本轮未新增分支，延续 Round 2 提示；非阻塞观察——`src/mail_core/accounts/health.py:118-120` 的 PostgreSQL 分支在账号已停用情况下仍会再次发布 `account.updated {sync_enabled: false}`，非 PostgreSQL 分支按状态变化抑制，仅可能产生一次幂等缓存失效刷新，无用户可见缺陷，不计 finding。
- 总体判断：前轮 2 条 important 与 3 条 minor 已消除，f0004 由 `t0288` 跟踪，f0006 已按精确过滤收窄，本轮零 finding，AC 8/8 复验有效，判 PASS。
- 系统性 follow-up：无新增；`t0282_code_f0004` 仍由 `t0288` 跟踪，Round 2 建议的缓存过滤收窄随 f0006 原位修复无需另建。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/Sidebar.tsx:976-1006` 在「所有账号」下渲染唯一 SB25/SB26，沿用 `.tree-category-heading` + `.tree-disclosure-slot`，Upload/Keyboard 图标互异并移除顶部 `.settings-button`；`src/frontend/src/components/Sidebar.test.tsx:1494-1546` 与 `tests/e2e/sidebar_tree.spec.ts:676-752` 断言折叠、独占选中、图标差异、分组区无副本及桌面/375px 几何对齐（`.scratch/e2e_t0282/stub_e2e.log` 24 passed）。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/store/mailStore.ts:127-135` 的 `openCodes/openOutbox` 共用 `navigationReset` 互斥，`src/frontend/src/components/Sidebar.tsx:638,655,748,980,992` 分类激活排除本地目录；`Sidebar.test.tsx:1526-1541` 与 `tests/e2e/sidebar_tree.spec.ts:732-740` 断言唯一 active 且无写请求；`tests/e2e/full_stack.spec.ts:735-770` 覆盖本地发件箱查看、续写与详情返回（`.scratch/e2e_t0282/full_stack.log` 第 10 条通过），`src/frontend/src/components/local_outbox.tsx` 未改动。
- AC-0003：TICK-VALID，re_verified。`src/mail_core/worker/main.py:579-600,744-751,800-802` 启动、续跑并停止独立索引线程；`src/mail_core/mail/application/verification_codes.py:97-153` 按启用账号有效位置筛选、按 `code_dirty DESC, sort_time DESC, id DESC` 排序并 `FOR UPDATE SKIP LOCKED` 分批提交；`src/mail_core/db/alembic/versions/20270101_0008_verification_priority.py:18-31` 触发器在标题/摘要/正文变化或移除时使旧标记失效；`tests/mail_core/test_verification_codes.py:195-293,297-361,363-392,394-487` 覆盖优先级、重启续跑、元数据/正文/摘要变更与移除失效及日志无明文（`.scratch/e2e_t0282/backend_tests_round3.log` 92 passed、`full_stack.spec.ts:828-833` 证明未打开目录前 Worker 已完成识别）。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/api/mail.py:736-746` 使用只读 session，`code_page` 以 `has_pending` 只读判断、不推进索引（`src/mail_core/mail/application/verification_codes.py:140-162,156-185`）；`:97-111` 过滤启用账号与 inbox/archive/other/junk 有效位置并按 `sort_time/id` 稳定分页；`tests/mail_core/test_verification_codes.py:120-193,195-293` 断言无 `is_read`/`RemoteOperation` 写入、混合位置去重、独立来信与倒序分页。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:74-89,105-142` 以 `indexing` 驱动提示与 500ms 轮询、提供刷新/重试/加载更早记录；`:86` 的 `gcTime: Infinity, staleTime: 0` 与 `src/frontend/src/hooks/useMailCoreRealtime.ts:46-55,56-116,130-141` 协作实现打开目录自动出现新码与切回立即展示有效缓存；`src/frontend/src/components/code_folder.test.tsx:84-102,105-141,143-162,164-181` 覆盖缓存复用、迟到响应防护、归档补齐自动出现与分页刷新，`.scratch/e2e_t0282/full_stack.log` 17 passed、`stub_e2e.log` 24 passed。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/hooks/useMailCoreRealtime.ts:56-116,130-141` 删除/位置失效/账号停用经 payload 精确过滤缓存并先取消在途查询，`src/frontend/src/components/verification_codes.tsx:78-82` 阻止迟到响应回填；`src/mail_core/accounts/health.py:51-59,95-151`、`src/mail_core/sync/engine.py:352-360`、`src/mail_core/mail/application/accounts.py:330-339,364-370` 补齐自动停用、目录移除与删除账号事件；`src/mail_core/mail/application/verification_codes.py:97-111,156-162` 查询侧排除停用账号与失效位置；`src/frontend/src/App.tsx:141,188`、`SettingsModal.tsx:323`、`src/frontend/src/app.sessionCache.test.tsx:26-42` 覆盖退出/未授权/重新登录清缓存；`tests/mail_core/test_verification_codes.py:394-513` 证明消息表与日志无明文验证码，`.scratch/e2e_t0282/api_8cc01a36a44d.log` 与 `worker_8cc01a36a44d.log` 无明文且 0 error。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:32-60,129-137` 默认遮码突出复制按钮、揭示后 `.code-candidates` 位于首行展示等宽数字与复制图标；`src/frontend/src/design-system/components.css:1957-2037` 保障不截断不挤压；`tests/e2e/sidebar_tree.spec.ts:754-862` 校验相对来源字号、WCAG 对比度、深色/选中态/360px 窄屏完整可见，`tests/e2e/full_stack.spec.ts:844-879` 校验字号/字重/等宽及刷新恢复遮码（`src/frontend/src/store/mailStore.ts:185` 强制 `hideCodes: true`），`.scratch/e2e_t0282/full_stack.log` 与 `stub_e2e.log` 对应用例通过。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:37-58,90-103,129-137` 按候选复制原字符串（保留前导零）、反馈就近渲染且隐藏态失败不回显数字，原信入口只调用 `/locate` 不写剪贴板；`src/frontend/src/components/code_folder.test.tsx:17-82` 与 `tests/e2e/full_stack.spec.ts:844-879` 校验多码分别复制、真实剪贴板值与 sentinel 不变；`tests/e2e/message_navigation.spec.ts:116-145` 覆盖原信沿用图片拦截且不标记已读。

coverage = 8 / 8

verdict: PASS
