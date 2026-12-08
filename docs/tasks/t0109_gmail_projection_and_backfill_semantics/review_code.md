# Task review t109（reviewer_focus: 代码）

- task：`t109_gmail_projection_and_backfill_semantics`
- spec：`docs/tasks/t109_gmail_projection_and_backfill_semantics/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：1
- reviewed_at：2026-12-01T01:40:00+08:00

reviewed_scope: 806d845cfe731033

## Findings

### t0109_code_f0001 - reconcile 末批账号级 view-only 清理按消息逐条查库（N+1）

- 严重度：minor
- 锚点：性能陷阱；非 blocking，无对应 AC 失败场景
- 位置：`src/mail_core/mail/storage/message_lifecycle.py:104-108`（逐条调用）、`:50-57`（每次调用重新 SELECT 全部 location）、`src/mail_core/sync/reconcile.py:260-265`（每个目录 reconcile 的末批都执行一次账号级全量扫描）
- 问题：`cleanup_view_only_messages` 先用一条查询取到全部孤儿消息，随后在循环内对每条消息调用 `delete_message_and_emit_removed`，该函数内部再按 `message_id` 查询全部 `MessageLocation`。孤儿数为 N 时产生 N 次额外往返，且全部发生在 reconcile 单批事务内；同时该账号级清理在每个 container 目录的 reconcile 末批都会重跑一次。升级前遗留 view-only 记录较多的大账号在首次巡逻时会出现长事务/超时风险。
- 建议：沿用 `_apply_delete_batch` 的批量口径——一次 `WHERE message_id IN (...)` 预取孤儿消息的 locations 与待发 `MESSAGE_REMOVED` 事件，再统一删除；或将账号级清理收敛到单目录/单次账户巡检触发，避免每目录重复执行。

### t0109_code_f0002 - `apply_delta_page` 圈复杂度已达高位且本轮继续增加分支

- 严重度：minor
- 锚点：圈复杂度（手算近似 McCabe > 15，本 task 净增分支）；非 blocking
- 位置：`src/mail_core/sync/delta.py:197`（函数体至 `:388`），本轮新增 `:206-212`（label 映射门控）、`:301-303`（view_membership 判定）、`:342-349`（dirty folder 归并）
- 问题：`apply_delta_page` 原本已承载 upsert/flag/delete 合并、事件、统计与 checkpoint 多职责，手算 CC 明显超过 15；本次又在其中加入 label 视图映射加载、view 成员变更判定和脏目录归并，函数更难以按分支审阅。当前未观察到由此产生的行为缺陷，属复杂度提示。
- 建议：抽出「加载 label 视图映射」为小函数，并把「view 成员变更 → 脏目录/统计事件收敛」收敛为共享 helper，降低主流程分支数。

### t0109_code_f0003 - `label_backfill` 模块 docstring 与新的增量同步语义不一致

- 严重度：minor
- 锚点：文档与实现不一致
- 位置：`src/mail_core/sync/label_backfill.py:1-7`
- 问题：模块 docstring 仍写 “Regular incremental sync fetches flags only, so messages ingested before label-aware metadata FETCH never acquired their view location.”，但本 task 已让正常 delta 的旧 UID flag FETCH 携带 `X-GM-LABELS`（`src/mail_core/providers/imap.py:1262-1300`）。该说明会误导维护者以为增量同步仍不读标签。
- 建议：将背景描述改为历史语义（“升级前/旧实现的增量同步只读 flags”）并说明当前增量路径已重读标签、回填仅用于修复历史缺失。

### t0109_code_f0004 - 运行时与迁移的 Gmail 归一化细节不一致（AC-0003 边界说明）

- 严重度：minor
- 锚点：AC-0003「运行时与新增迁移使用同一域名/精确 host 边界」
- 位置：`src/mail_core/mail/domain/folder_views.py:50-68`（runtime 归一化）与 `src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:48-66`（SQL 谓词）
- 问题：双方共用 `GMAIL_EMAIL_DOMAINS` / `GMAIL_IMAP_HOSTS` 常量，但归一化不同：runtime 对 host 做 `strip().lower().rstrip(".")`、对 email 做 outer strip + 域名 `rstrip(".")`；迁移 SQL 只 `btrim(..., '.')`（不去空白）且 email 用 `split_part(email,'@',2)`。可复现差异示例：`config={"host": " imap.gmail.com "}`（runtime 判 Gmail，迁移漏转）、`email="user@gmail.com."`（runtime 判 Gmail，`split_part` 得 `gmail.com.` 不命中）、`host=".imap.gmail.com"`（迁移 `btrim` 命中，runtime 不命中）。现有正常配置数据不受影响，但一旦命中差异，运行时会把账号当 Gmail 而迁移未做目录/状态处置。
- 建议：在 SQL 中补齐与 `gmail_config_host` 相同的空白处理和域名归一化（或先落规范化 host 再比对），并补一条含空白的 host-only 迁移用例锁定一致性。

## 结论

- 前轮 finding 复核：不适用（Round 1）。
- 本轮新发现：4 条（minor 4，无 critical / important）。
- 未进表的提示：
    - 文件过大（本 task 净增且超 800 行实现阈值，按规则只在结论列出）：`src/mail_core/providers/imap.py` 1677 行、`src/mail_core/db/baseline.py` 1383 行（+1）、`src/mail_core/sync/delta.py` 876 行。
    - 复杂度提示（≥10 未达 15）：`_parse_gm_labels`（`src/mail_core/providers/imap.py:567`）手算 CC ≈ 13，属既有解析器，本 task 仅增加截断判定。
    - 范围外观察：迁移对被转换目录执行 `DELETE FROM message_locations` 与一次性大 `IN` 删除孤儿消息（`20261130_0011...py:132-158`），大邮箱升级窗口需关注；仅存在于被转换聚合目录的消息（含归档且无其他物理容器标签的 Gmail 消息）会被删除，属 `docs/blueprint/decisions/20261130_gmail_projection_snapshot_semantics.md` 已批准处置，本轴不另立 finding。`docs/blueprint/testing.md` 更新的门禁 `-k "test_gmail or test_t109"` 未包含 `tests/mail_core/test_imap_gm_labels.py` 的协议 stub 单测，仅靠全量门禁覆盖。
- 总体判断：实现层三态标签快照、物理位置权威、Gmail 精确身份、版本化回填完成与幂等重跑均已按契约落地，定向复跑与全量 PG 工件均通过；无未解决 critical / important，判 PASS（本条仅代码轴）。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`RemoteMessageMeta.labels` 三态（`src/mail_core/providers/base.py:40-46`）；metadata/delta upsert/flag 三入口共用 `sync_label_view_memberships` 替换成员（`src/mail_core/sync/metadata.py:178-209`、`src/mail_core/sync/delta.py:145-183`），旧 UID FETCH 读取 `X-GM-LABELS` 且缺失/截断返回 None（`src/mail_core/providers/imap.py:567-631`、`:1248-1309`），view 统计事件在 `src/mail_core/sync/delta.py:342-366` 收敛；定向门禁 55 passed。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/storage/message_lifecycle.py` 统一以物理位置判存活并删除残留 view；delta delete（`src/mail_core/sync/delta.py:306-341`）与 reconcile（`src/mail_core/sync/reconcile.py:85-96`、`:257-280`）共用；`test_t109_delta_delete_removes_message_when_only_view_location_remains` 等 4 条 t109 PG 用例与定向门禁 55 passed 覆盖删除/保留/reconcile 清理。
- AC-0003：TICK-VALID，re_verified。`is_gmail_account` 仅按邮箱域名或精确 host 白名单（`src/mail_core/mail/domain/folder_views.py:50-78`），迁移从同一模块导入常量集合生成谓词（`20261130_0011...py:35-66`），`test_t109_gmail_identity_migration` 覆盖 host-only 转换、`notgmail` 负例、checkpoint/队列/stats 处置与 downgrade；diff 未改 0004/0007。
- AC-0004：TICK-VALID，re_verified。`is_label_backfill_complete` 要求时间戳与算法版本同时匹配（`src/mail_core/sync/label_backfill.py:44-53`），运行开始失效版本（`:124-131`），存在失败目录直接返回 failed 不写完成（`:167-182`），全成功才写版本（`:183-188`）；迁移新增版本列但保留历史时间戳（`20261130_0011...py:178-182`），`test_backfill_*` 用例覆盖失败态与旧记录默认重跑。
- AC-0005：TICK-VALID，re_verified。回填选择重放全部目录，`upsert_messages` 与 `sync_label_view_memberships` 均先查存在再增删（`src/mail_core/sync/metadata.py:141-162`、`:180-209`），重跑不产生重复 `message_locations`；`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后唯一 location 数不变且失败目录补齐。
- AC-0006：TICK-VALID，trust_prior。后端 full PG junit 工件 `.scratch/test_runs/5c7af455a4b14fc289a3d340add0eb62/junit.xml` 为 2514 tests / 0 failures / 2 skipped 且包含 t109 用例（改动 mtime 均早于该 run），本轴另重跑定向 `scripts/run-mail-core-tests.sh run -k "test_gmail or test_t109"` 55 passed；模板/前端/桌面/敏感扫描/黑盒门禁依赖本轮并行测试轴门禁记录，未由本轴独立重跑。

coverage = 5 / 6

verdict: PASS

## Round 2 (2026-12-01T05:05:48+08:00)

reviewed_scope: 4811c447413d37d1

### 前轮 finding 复核

- t0109_code_f0001（minor，N+1）：已消除。`cleanup_view_only_messages` 先一次查询取孤儿消息、再一次 `message_id IN (...)` 预取全部位置并批量删除/发事件，循环内不再逐消息查库（`src/mail_core/mail/storage/message_lifecycle.py:88-121`）；按目录重复扫描属 reconcile 收敛语义，保留可接受。残留批量 `IN` 规模问题见结论提示。
- t0109_code_f0002（minor，`apply_delta_page` 复杂度）：同意撤回。标签替换已收敛到 `sync_label_view_memberships`（`src/mail_core/sync/metadata.py:62-97`），三入口共用；本轮未发现该函数分支导致的行为缺陷，复杂度仍高仅作结论提示，不重复阻断。
- t0109_code_f0003（minor，模块 docstring）：已消除。`src/mail_core/sync/label_backfill.py:1-9` 已改为“历史增量只读 flags、当前 delta 重读标签”的表述，与 `src/mail_core/providers/imap.py:1262-1301` 一致。
- t0109_code_f0004（minor，运行时/迁移归一化不一致）：前轮举证场景已消除。迁移谓词改为 `btrim(..., ' ')` + `rtrim(..., '.')`，与 runtime 的空白/尾点归一化对齐（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:48-63`），迁移夹具改用带空白 host-only 配置并在升级中真实命中（`tests/mail_core/test_t109_gmail_identity_migration.py:81`）。残留差异见结论提示，不另立 blocker。

### 前轮修复过程引入的新问题 / 本轮新发现

### t0109_code_f0005 - `_flag_patch_values` 的 A366 注释仍声明 flag patch 只允许 is_read/is_flagged

- 严重度：minor
- 锚点：文档与实现不一致（非 AC 失败）
- 位置：`src/mail_core/sync/delta.py:79-88`
- 问题：注释“A366: a flag patch may only carry is_read / is_flagged”与同一函数刚加入的 `"labels"` 白名单直接矛盾。后续维护者按注释理解会把 labels 视为非法/应被丢弃，或在下一次重构中再次删掉标签透传。
- 建议：把注释改为允许 `is_read / is_flagged / labels（完整快照）`，保留“任意其他键必须丢弃，避免 `replace(**flags)` TypeError”的原意。

### t0109_code_f0006 - 标签快照移除最后一个 view 位置后残留零位置消息，reconcile 清理无法覆盖

- 严重度：minor
- 锚点：不变量「消息只有在至少一个物理容器位置存在时才保留」（`docs/blueprint/domain.md` 与 `docs/blueprint/decisions/20261130_gmail_projection_snapshot_semantics.md`）；非 AC-0001/002 打勾项的失败场景
- 位置：`src/mail_core/sync/metadata.py:92-97`（只删 view location，不判存活）、`src/mail_core/sync/delta.py:151-162`（flag patch 复用同一 helper）、`src/mail_core/mail/storage/message_lifecycle.py:88-96`（cleanup 查询要求仍存在 VIEW location）
- 问题：可复现路径——升级前遗留的 view-only 成员（仅有 `[Gmail]/Important` 位置）在 reconcile 清理前收到旧 UID flag delta，快照不含 `\Important` 时唯一位置被删除；`sync_label_view_memberships` 不做生命周期判定，`cleanup_view_only_messages` 又只选“仍有 view location”的消息，于是消息行长期保留（直到该目录下一次完整 metadata 重扫重新造物理位置），且 `message_search` 行随消息保留（FK 仅随 message 删除级联），搜索仍能命中一个不属于任何目录的邮件。现有 t109 用例只覆盖 delete/reconcile 两条清理路径，不覆盖该组合。
- 建议：成员移除后复用 `remaining_locations` 判定，若消息已无任何位置则走 `delete_message_and_emit_removed`；或把 cleanup 查询扩展为“无物理位置”的孤儿（含零位置）并在该路径触发。

### 本轮复核结论

- 本轮新发现：2 条（minor 2，无 critical / important）。
- 未进表的提示：
    - 文件过大（本 task 净增且超 800 行实现阈值，按规则只在结论列出）：`src/mail_core/providers/imap.py` 1677 行（+37）、`src/mail_core/db/baseline.py` 1383 行（+1）、`src/mail_core/sync/delta.py` 876 行（+65）；测试 `tests/mail_core/test_t092_orthogonal_folder_lifecycle.py` 745 行（过 600 测试阈值，未到 1200）。
    - 复杂度提示（≥10 未达 15，或已按撤回处理）：`apply_delta_page` 仍高（前轮 f002 已撤回）；`_parse_gm_labels` 手算 CC ≈13（既有解析器，本 task 仅加截断判定）。
    - 性能/规模观察：每个含 labels 的 delta 页都会把全部 view 文件夹加入 dirty 并重算 stats/发 `folder.stats_updated`，即使成员未变化（`src/mail_core/sync/delta.py:301-303`、`:348-349`），属通知与查询冗余；`cleanup_view_only_messages`（`src/mail_core/mail/storage/message_lifecycle.py:99-105`）与迁移的大量 `IN :ids`（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:157-160`）未分批，超大账号接近 PG 绑定参数上限。
    - 迁移侧观察：删除 pending/claimed 同步 job 时未同步收敛 `sync_request_targets`，依赖 `converge_stalled_targets` 在 30 分钟后把相关 target 置 failed（`src/mail_core/sync/execution.py:480-560`）；物理容器 checkpoint/队列/统计保留已在迁移测试断言。
    - 归一化残留：runtime `strip()` 覆盖全部空白、SQL `btrim(..., ' ')` 只处理空格；email 取最后 `@` 段 vs `split_part(..., '@', 2)`，仅影响含 tab/多 `@` 的非典型配置。
- 总体判断：实现层 AC 均有真实实现，定向 PG 复跑 56 passed，未发现未解决的 critical / important，判 PASS（本条仅代码轴；测试轴见 `review_test.md`）。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`RemoteMessageMeta.labels` 三态（`src/mail_core/providers/base.py:40-46`）；IMAP metadata 与旧 UID delta 均请求 `X-GM-LABELS`，缺失/截断返回 None、明确空列表返回 `()`（`src/mail_core/providers/imap.py:567-620`、`:1136-1165`、`:1262-1301`）；metadata/delta upsert/flag 三入口共用 `sync_label_view_memberships` 替换成员并驱动 stats/outbox（`src/mail_core/sync/metadata.py:196-208`、`src/mail_core/sync/delta.py:151-162`、`:301-366`）；本轮重跑定向 `test_gmail or test_t109` 56 passed。
- AC-0002：TICK-VALID，re_verified。`has_physical_location`/`delete_message_and_emit_removed` 统一物理位置权威（`src/mail_core/mail/storage/message_lifecycle.py:31-62`）；delta delete（`src/mail_core/sync/delta.py:322-333`）与 reconcile 批删除/末批账号清理（`src/mail_core/sync/reconcile.py:39-98`、`:257-280`）共用；定向用例覆盖 view-only 删除、保留另一物理位置、升级前 orphan 清理与 `unified_inbox` 可见性，56 passed。
- AC-0003：TICK-VALID，re_verified。`is_gmail_account` 仅按邮箱域名或精确 host 白名单，`imap_host` 优先并空白回落 `host`（`src/mail_core/mail/domain/folder_views.py:50-78`）；迁移从同一模块导入常量构造谓词（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:35-93`），只转换旧谓词漏判的 host-only 账号并处置 checkpoint/瞬态队列/patrol/stats/位置（`:121-223`），downgrade 可逆（`:226-278`）；diff 未改 0004/0007；迁移用例在真实 PG 建库升级/降级通过。
- AC-0004：TICK-VALID，re_verified。`is_label_backfill_complete` 要求时间戳与算法版本同时匹配（`src/mail_core/sync/label_backfill.py:46-55`），运行开始失效版本并保留历史时间戳（`:129-133`），失败目录直接返回 failed 不写完成（`:177-184`），全成功才写版本（`:185-190`），CLI 按该 helper 选择默认重跑对象（`src/mail_core/__main__.py:91-114`）；迁移新增版本列且旧时间戳保留（`20261130_0011...py:181-185`）；定向 backfill/CLI 用例与 56 passed 覆盖失败态和旧记录重跑。
- AC-0005：TICK-VALID，re_verified。默认重放全部目录，`upsert_messages` 先查 (account, remote_id) 与 (message, folder) 再增删，view 成员由快照集合替换（`src/mail_core/sync/metadata.py:118-208`），重跑不产生重复 `message_locations`；`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后唯一 location 数不变且失败目录补齐，定向门禁 56 passed。
- AC-0006：TICK-VALID，trust_prior。后端 full PG junit 工件 `.scratch/test_runs/1cf47fd2737c42be913c855683338248/junit.xml` 为 2515 collected / 2513 passed / 0 failed / 2 skipped，mtime 晚于全部源代码改动（源码 mtime 均 ≤01:42，工件 04:46），本轴另用官方 runner 重跑定向 `test_gmail or test_t109` 56 passed；模板/前端/桌面/敏感扫描/blackbox 门禁依赖测试轴的独立门禁记录，本轴未独立重跑，故按 trust_prior 记。

coverage = 5 / 6

verdict: PASS

## Round 3 (2026-12-01T06:41:00+08:00)

reviewed_scope: 7c56fb41169deda7

### 前轮 finding 复核

- t0109_code_f0001（minor，cleanup N+1）：已消除且未回归。`cleanup_view_only_messages` 仍先取孤儿消息、再 `message_id IN (...)` 预取位置并批量删除/发事件（`src/mail_core/mail/storage/message_lifecycle.py:92-121`）；同一 helper 的逐消息查询在 reconcile 批删除路径仍存在，另立本轮 f007。
- t0109_code_f0002（minor，`apply_delta_page` 复杂度）：维持撤回。标签替换仍收敛在共享 helper（`src/mail_core/sync/metadata.py:62-97`），本轮未发现该函数分支导致的行为缺陷，复杂度只作结论提示。
- t0109_code_f0003（minor，`label_backfill` docstring）：已消除。模块 docstring 仍为“历史增量只读 flags、当前 delta 重读标签”的表述（`src/mail_core/sync/label_backfill.py:1-9`）。
- t0109_code_f0004（minor，runtime/迁移归一化）：前轮举证场景已消除。迁移谓词为 `btrim(..., ' ')` + `rtrim(..., '.')`，迁移夹具 `{"host": " imap.gmail.com "}` 真实命中（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:76-91`、`tests/mail_core/test_t109_gmail_identity_migration.py:81`）；仅剩 tab / 多 `@` 非典型残差，见结论提示。
- t0109_code_f0005（minor，A366 注释）：已消除。注释改为“is_read / is_flagged 加完整 labels 快照”，白名单同步包含 `labels` 且仍丢弃 `None` 值（`src/mail_core/sync/delta.py:79-97`）。
- t0109_code_f0006（minor，零位置遗留消息）：已消除。flag 路径应用标签快照后用 `remaining_locations` 一次判定，无物理位置时删除消息并发 `MESSAGE_REMOVED`，同时从 `flag_touched` 移除并同步 `deleted`/`flagged` 计数（`src/mail_core/sync/delta.py:297-322`）；新增 PG 用例 `test_label_removal_on_view_only_legacy_message_deletes_the_message` 断言消息删除、`message.removed` 事件与 `unified_inbox(important)` 为空（`tests/mail_core/test_gmail_label_views.py:590-635`），定向复跑 57 passed。

### 本轮新发现

### t0109_code_f0007 - reconcile 批删除循环重新引入逐消息位置查询（N+1）

- 严重度：minor
- 锚点：性能（非 AC 失败）；大批量 reconcile 删除时单批延迟随删除数线性增长，远程/高延迟库上可能逼近任务超时。
- 位置：`src/mail_core/sync/reconcile.py:89-95`，`src/mail_core/mail/storage/message_lifecycle.py:51-55`
- 问题：`_apply_delete_batch` 已用一次 `remaining_locations` 批量分类，但循环内对每个无物理位置的待删消息调用 `delete_message_and_emit_removed`，该 helper 再次按 `message_id` 单独查询全部 `MessageLocation`。最常见的“整批消息确实删除”场景下，200-action 批次新增最多 200 次往返，正是同函数 docstring 所述 B5b 已消除的每消息查询模式；该 helper 的批量版只在 `cleanup_view_only_messages` 中成立。
- 建议：让 helper 接受调用方已预取的 locations 映射（或提供批量版本），在本批次一次 `IN` 查询内删除残余 view 位置并批量构造 `MESSAGE_REMOVED` 事件。

### t0109_code_f0008 - `_fetch_flags_for_uids` docstring 未反映新增的 X-GM-LABELS 读取

- 严重度：minor
- 锚点：文档与实现不一致
- 位置：`src/mail_core/providers/imap.py:1257-1263`
- 问题：docstring 仍写 “FETCH FLAGS for MODSEQ-changed UIDs and emit flag deltas”，但本 task 已按 `X-GM-EXT-1` capability 追加 `X-GM-LABELS` 并把完整标签快照写入 `DeltaChange.flags["labels"]`（缺失/截断时不写）。后续维护者按注释理解会漏掉该路径，或在下一次重构中再次把 `labels` 当作非 flag 字段删除，直接回退 AC-0001 的增量标签收敛。
- 建议：在 docstring 说明该入口同时读取完整标签快照、缺失/截断时仅保留现状，并注明无 CONDSTORE 的 sweep 也走同一入口。

### 本轮复核结论

- 本轮新发现：2 条（minor 2，无 critical / important）。
- 未进表的提示：
    - 文件过大（本 task 净增且超阈值，按规则仅列路径/行数）：`src/mail_core/providers/imap.py` 1677 行（+37）、`src/mail_core/sync/delta.py` 902 行（+112）、`src/mail_core/db/baseline.py` 1383 行（+1）；测试 `tests/mail_core/test_t092_orthogonal_folder_lifecycle.py` 745 行、`tests/mail_core/test_gmail_label_views.py` 635 行（本 task 新增 367 行后越过 600）。
    - 复杂度提示：`apply_delta_page` 仍高（前轮 f002 已撤回，仅提示）；`_parse_gm_labels` 手算 CC ≈ 13（既有解析器，本 task 仅增加截断判定）。
    - 门禁文案精度：`docs/blueprint/testing.md` 的 Gmail 门禁 `-k "test_gmail or test_t109"` 实际未选中 `tests/mail_core/test_imap_gm_labels.py`（本轮定向运行 57 passed，选中类不含该模块），协议解析用例仅由全量门禁覆盖。
    - 迁移/批量残差：迁移的孤儿消息 `DELETE ... IN :message_ids` 与转视图目录的 `IN :folder_ids` 未分批，超大账号接近 PG 绑定参数上限；删除 pending/claimed job 未同步收敛 `sync_request_targets`，依赖 `converge_stalled_targets` 兜底。均为既有观察，本轮未观察到行为缺陷。
    - 归一化残差：runtime `strip()` / `rsplit("@")` 与 SQL `btrim(..., ' ')` / `split_part(..., '@', 2)` 对 tab、多 `@` 等非典型配置仍不一致；正常配置不受影响。
- 总体判断：实现层 AC 均有真实实现，前轮 f001–f006 均已闭环且未见修复回归；本轮仅 2 条 minor（批量查询与注释），全量官方 runner 工件 `2516 tests / 0 failures / 2 skipped`（2514 passed）晚于全部源码/测试 mtime，本轴另定向复跑 `test_gmail or test_t109` 57 passed；判 PASS（本条仅代码轴）。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`RemoteMessageMeta.labels` 三态（`src/mail_core/providers/base.py:46-47`）；IMAP metadata 与旧 UID flag FETCH 均请求 `X-GM-LABELS`，缺失/截断返回 None、明确空列表返回 `()`（`src/mail_core/providers/imap.py:567-631`、`:1259-1301`）；metadata/delta upsert/flag 三入口共用 `sync_label_view_memberships` 替换成员并驱动 view 统计/outbox（`src/mail_core/sync/metadata.py:62-97`、`:196-208`，`src/mail_core/sync/delta.py:151-162`、`:327-375`）；定向复跑 57 passed。
- AC-0002：TICK-VALID，re_verified。`has_physical_location` / `delete_message_and_emit_removed` 统一物理位置权威（`src/mail_core/mail/storage/message_lifecycle.py:22-67`）；delta delete（`src/mail_core/sync/delta.py:332-367`）与 reconcile 批删除/末批账号清理（`src/mail_core/sync/reconcile.py:39-96`、`:257-284`）共用；t109 PG 用例覆盖 view-only 删除、保留另一物理位置、升级前 orphan 清理与 `unified_inbox`，定向 57 passed。
- AC-0003：TICK-VALID，re_verified。`is_gmail_account` 仅按邮箱域名或精确 host 白名单，`imap_host` 优先并空白回落 `host`（`src/mail_core/mail/domain/folder_views.py:50-78`）；迁移从同一模块导入常量构造谓词（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:76-97`），只转换旧谓词漏判的 host-only 账号并处置 checkpoint/瞬态队列/patrol/stats/位置（`:149-179`、`:181-223`），downgrade 可逆（`:226-278`）；diff 未改 0004/0007；真实 PG 迁移用例通过。
- AC-0004：TICK-VALID，re_verified。`is_label_backfill_complete` 要求时间戳与算法版本同时匹配（`src/mail_core/sync/label_backfill.py:51-55`），运行开始失效版本并保留历史时间戳（`:129-133`），失败目录直接返回 failed 不写完成（`:174-184`），全成功才写版本（`:185-189`），CLI 按该 helper 选择默认重跑对象（`src/mail_core/__main__.py:86-114`）；迁移新增版本列且旧时间戳保留（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:183-186`）；backfill/CLI PG 用例与定向 57 passed 覆盖失败态和旧记录默认重跑。
- AC-0005：TICK-VALID，re_verified。默认重放全部目录；`upsert_messages` 先查 (account, remote_id) 与 (message, folder) 再增删，view 成员由快照集合替换（`src/mail_core/sync/metadata.py:118-251`），重跑不产生重复 `message_locations`；`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后 3 个唯一 location 且失败目录补齐，定向 57 passed。
- AC-0006：TICK-VALID，trust_prior。依赖实施侧官方 runner 全量 PG 工件 `.scratch/test_runs/32fb24857da5425cb3540f56cd42f6fa/junit.xml`（2516 tests / 0 failures / 2 skipped，mtime 06:24 晚于全部源码/测试 mtime）与 `test_cmd` / 黑盒记录；本轴独立复跑定向 `test_gmail or test_t109` 57 passed，未独立重跑模板/前端/桌面/敏感扫描/黑盒门禁。

coverage = 5 / 6

verdict: PASS

## Round 4 (2026-12-01T08:01:37+08:00)

reviewed_scope: e6504f16182735b1

### 前轮 finding 复核

- t0109_code_f0001（minor，账号级 view-only 清理 N+1）：已消除且未回归。`cleanup_view_only_messages` 先 `flush` 后一次选出孤儿，再交 `delete_messages_and_emit_removed` 用一次 `IN` 预取全部位置并批量删除/发事件，循环内无逐消息查库（`src/mail_core/mail/storage/message_lifecycle.py:83-119`、`:43-79`）。
- t0109_code_f0002（minor，`apply_delta_page` 复杂度）：同意维持撤回。标签替换仍收敛在 `sync_label_view_memberships`（`src/mail_core/sync/metadata.py:62-97`），三入口共用；本轮未发现该函数分支导致的行为缺陷，复杂度仅作结论提示。
- t0109_code_f0003（minor，模块 docstring）：已消除。`src/mail_core/sync/label_backfill.py:1-9` 仍为“历史增量只读 flags、当前 delta 已重读标签、回填仅是历史修复路径”的表述，与 `src/mail_core/providers/imap.py:1257-1301` 一致。
- t0109_code_f0004（minor，runtime/迁移归一化）：前轮举证场景已消除。迁移谓词用 `btrim(..., ' ')` + `rtrim(..., '.')`，夹具 `{"host": " imap.gmail.com "}` 在升级中真实命中（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:48-71`、`tests/mail_core/test_t109_gmail_identity_migration.py:81`）；仅剩 tab / 多 `@` 非典型残差，见结论提示。
- t0109_code_f0005（minor，A366 注释）：已消除。注释与白名单一致（`is_read / is_flagged / labels（完整快照）`，仍丢弃 `None` 值）（`src/mail_core/sync/delta.py:80-97`）。
- t0109_code_f0006（minor，零位置遗留消息）：已消除。flag 路径应用快照后用 `remaining_locations` 一次判定，无物理位置时经 `delete_message_and_emit_removed` 删除消息并发 `MESSAGE_REMOVED`，同时从 `flag_touched` 移除并同步计数（`src/mail_core/sync/delta.py:297-326`）；回归用例 `test_label_removal_on_view_only_legacy_message_deletes_the_message` 在官方全量工件与本次定向复跑中均通过。
- t0109_code_f0007（minor，reconcile 批删除 N+1）：已消除。`_apply_delete_batch` 批量取消息与目录位置、flush 删除后以一次 `remaining_locations` 分类，再把全部孤儿交给 `delete_messages_and_emit_removed` 一次 `IN` 预取后删除并发事件；循环内不再逐消息查位置（`src/mail_core/sync/reconcile.py:39-93`、`src/mail_core/mail/storage/message_lifecycle.py:43-79`）。本轮未发现该修复引入的事件顺序/计数回归。
- t0109_code_f0008（minor，`_fetch_flags_for_uids` docstring）：已消除。docstring 明确同时读取 `X-GM-LABELS`，实现按 capability 追加字段、解析失败/截断不写 `labels`（`src/mail_core/providers/imap.py:1257-1301`）。

### 本轮新发现

### t0109_code_f0009 - delta delete 循环仍按消息逐条查库（未复用批量口径）

- 严重度：minor
- 锚点：性能陷阱（非 AC 失败）；单页大量 delete 时事务内查询数随消息线性增长。
- 位置：`src/mail_core/sync/delta.py:332-359`（`:352` 每条消息调用 `remaining_locations`，`:354-358` 每条孤儿再调用删除 helper），`src/mail_core/mail/storage/message_lifecycle.py:60-65`（helper 内又做一次 `IN` 位置查询）
- 问题：每个 delete change 依次执行 Message 查询、当前目录位置查询、单消息 `remaining_locations`，孤儿再多一次 helper 预取，约 3-4 次往返/消息；同一 helper 已支持列表，reconcile 批删除（`:39-93`）也已按批分类，说明该路径可批量而未批量。IMAP delta 页可一次返回上百个删除，单页事务因此产生数百次往返，属于 f001/f007 同类的未收敛模式（其中 Message/位置查询为既有结构，本 task 又新增了 helper 的额外查询）。
- 建议：在 delete 循环前一次性取本页全部待删消息与位置，循环内只做内存判定，最后把孤儿列表交给 `delete_messages_and_emit_removed` 一次预取删除，沿用 reconcile 的批量口径。

### 本轮复核结论

- 本轮新发现：1 条（minor 1，无 critical / important）。
- 未进表的提示：
    - 文件过大（本 task 净增且超阈值，按规则仅列路径/行数）：`src/mail_core/providers/imap.py` 1677 行（净 +11）、`src/mail_core/sync/delta.py` 902 行（净 +89）；测试 `tests/mail_core/test_gmail_label_views.py` 635 行（+367）、`tests/mail_core/test_t092_orthogonal_folder_lifecycle.py` 745 行（+255）。`src/mail_core/db/baseline.py` 虽 1383 行，但本 task 仅 1 行常量替换、净增 0，不列入。
    - 复杂度提示：`apply_delta_page`（`src/mail_core/sync/delta.py:197-414`）仍高（f002 已撤回，仅提示）；`_parse_gm_labels`（`src/mail_core/providers/imap.py:567-620`）手算 CC ≈ 13，属既有解析器，本 task 只加截断判定。
    - 视图统计冗余：任何含 labels 快照的 delta 页都会把全部 view 目录加入 dirty 并逐页重算统计、发 `folder.stats_updated`，即使成员未变化（`src/mail_core/sync/delta.py:327-329`、`:368-375`）；大 Gmail 账号上属多余的聚合查询与通知抖动，前轮已作提示，未升级为 finding。
    - 清理扫描范围：`cleanup_view_only_messages` 在每个 container 目录 reconcile 的末批都做一次账号级孤儿扫描（`src/mail_core/sync/reconcile.py:257-262`），属已接受的 reconcile 收敛触发方式。
    - 迁移/批量残差：迁移的 `DELETE ... IN :message_ids` / `IN :folder_ids` 未分批（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:132-183`），超大账号接近 PG 绑定参数上限；删除 pending/claimed job 未同步收敛 `sync_request_targets`，依赖 `converge_stalled_targets` 兜底。
    - 归一化残差：runtime `strip()` / `rsplit("@")` 与 SQL `btrim(..., ' ')` / `split_part(..., '@', 2)` 对 tab、多 `@` 等非典型配置仍不一致；正常配置不受影响。
    - 门禁文案精度：`docs/blueprint/testing.md` 的 Gmail 门禁 `-k "test_gmail or test_t109"` 不选中 `tests/mail_core/test_imap_gm_labels.py`（协议解析 stub）与 t092 的新增用例，二者仅由全量 PG 门禁覆盖。
- 总体判断：前轮 f001–f008 的修复均以当前 diff 核实闭环且无回归；本轮仅 1 条性能 minor；官方 runner 全量 PG 工件 `.scratch/test_runs/cb8e1ca8f96e4c7ab478febbebeef7fd` 为 2516 collected / 2514 passed / 0 failed / 2 skipped、exit 0，junit mtime 07:45:53 晚于全部源码/测试 mtime（最大 07:04:26），本轴另独立复跑定向 `test_gmail or test_t109` 57 passed（`reviewed_scope` 复算后无代码变化）；判 PASS（本条仅代码轴）。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`RemoteMessageMeta.labels` 三态（`src/mail_core/providers/base.py:44-47`）；IMAP metadata 与旧 UID flag FETCH 均按 `X-GM-EXT-1` 请求 `X-GM-LABELS`，缺失/截断返回 `None`、明确空列表返回 `()`（`src/mail_core/providers/imap.py:567-620`、`:1136-1166`、`:1257-1301`）；metadata upsert 与 delta upsert/flag 三入口共用 `sync_label_view_memberships` 替换成员并驱动 view 统计/outbox（`src/mail_core/sync/metadata.py:62-97`、`:196-251`、`:304-375`，`src/mail_core/sync/delta.py:151-183`、`:327-375`）；官方全量与本次定向 57 passed 覆盖三态整链。
- AC-0002：TICK-VALID，re_verified。`has_physical_location` / `delete_messages_and_emit_removed` 统一物理位置权威（`src/mail_core/mail/storage/message_lifecycle.py:22-79`）；delta delete（`src/mail_core/sync/delta.py:332-367`）与 reconcile 批删除/末批账号清理（`src/mail_core/sync/reconcile.py:39-93`、`:254-281`）共用；官方全量与定向 57 passed 覆盖 view-only 删除、另一物理位置保留、升级前 orphan 清理与 `unified_inbox` 可见性。
- AC-0003：TICK-VALID，re_verified。`gmail_config_host` / `is_gmail_email` / `is_gmail_account` 只按邮箱域名或精确 host 白名单，`imap_host` 优先并空白回落 `host`（`src/mail_core/mail/domain/folder_views.py:12-15`、`:50-78`）；迁移从同一模块导入常量构造谓词（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:35-97`），只转换旧谓词漏判的 host-only 账号并处置 checkpoint/瞬态队列/patrol/stats/位置（`:121-183`、`:181-223`），downgrade 可逆（`:226-278`）；diff 未改 0004/0007；真实 PG 迁移用例在官方全量与定向复跑中通过。
- AC-0004：TICK-VALID，re_verified。`is_label_backfill_complete` 要求时间戳与算法版本同时匹配（`src/mail_core/sync/label_backfill.py:46-55`），运行开始失效版本并保留历史时间戳（`:129-133`），存在失败目录直接返回 failed 不写完成（`:174-184`），全成功才写版本（`:185-190`），CLI 按该 helper 选择默认重跑对象（`src/mail_core/__main__.py:86-114`）；迁移新增版本列且旧时间戳保留（`20261130_0011...py:181-185`）；backfill/CLI 用例与定向 57 passed 覆盖失败态和旧记录默认重跑。
- AC-0005：TICK-VALID，re_verified。默认重放全部目录；`upsert_messages` 先查 (account, remote_id) 与 (message, folder) 再增删，view 成员由完整快照集合替换（`src/mail_core/sync/metadata.py:118-251`），重跑不产生重复 `message_locations`；`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后唯一 location 数不变且失败目录补齐，官方全量与定向复跑均通过。
- AC-0006：TICK-VALID，trust_prior。依赖实施侧官方 runner 全量 PG 工件 `.scratch/test_runs/cb8e1ca8f96e4c7ab478febbebeef7fd/junit.xml`（2516 collected / 2514 passed / 0 failed / 2 skipped / exit 0，mtime 07:45:53 晚于全部源码/测试 mtime 07:04:26）与 `test_cmd` / 黑盒记录；本轴独立复跑定向 `test_gmail or test_t109` 57 passed，未独立重跑全量与模板/前端/桌面/敏感扫描/黑盒门禁。

coverage = 5 / 6

verdict: PASS

## Round 5 (2026-12-01T08:14:21+08:00)

reviewed_scope: 421edd7f88b0e9ae

### 前轮 finding 复核

- t0109_code_f0001（minor，账号级 view-only 清理 N+1）：已消除且未回归。`cleanup_view_only_messages` 先 `flush` 后选出 view-only 孤儿，再交 `delete_messages_and_emit_removed` 一次 `IN` 预取位置并批量删除/发事件（`src/mail_core/mail/storage/message_lifecycle.py:83-119`、`:43-72`），循环内无逐消息查库。
- t0109_code_f0002（minor，`apply_delta_page` 复杂度）：同意维持撤回。标签替换仍收敛在共享 `sync_label_view_memberships`（`src/mail_core/sync/metadata.py:62-97`），三入口共用；本轮未发现该函数分支导致的行为缺陷，复杂度只作结论提示。
- t0109_code_f0003（minor，模块 docstring）：已消除且未回归。`src/mail_core/sync/label_backfill.py:1-10` 仍为“历史增量只读 flags、当前 delta 已重读标签、回填只修复历史”的表述。
- t0109_code_f0004（minor，runtime/迁移归一化）：前轮举证场景已消除且未回归。迁移谓词为 `btrim(..., ' ')` + `rtrim(..., '.')`，夹具 `{"host": " imap.gmail.com "}` 真实命中（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:48-71`、`tests/mail_core/test_t109_gmail_identity_migration.py:81`）；仅剩 tab / 多 `@` 非典型残差，见结论提示。
- t0109_code_f0005（minor，A366 注释）：已消除且未回归。注释与白名单一致（`is_read / is_flagged / labels`，仍丢弃 `None`）（`src/mail_core/sync/delta.py:80-97`）。
- t0109_code_f0006（minor，零位置遗留消息）：已消除且未回归。flag 路径应用标签快照后用 `remaining_locations` 判定，无物理位置时经 `delete_message_and_emit_removed` 删除并发 `MESSAGE_REMOVED`，同步调整 `deleted`/`flagged` 计数（`src/mail_core/sync/delta.py:297-326`）；回归用例在官方全量与本次定向复跑中通过。
- t0109_code_f0007（minor，reconcile 批删除 N+1）：已消除且未回归。`_apply_delete_batch` 批量取消息/目录位置、flush 删除后一次 `remaining_locations` 分类，孤儿交批量 helper 一次 `IN` 预取删除并发事件（`src/mail_core/sync/reconcile.py:39-93`、`src/mail_core/mail/storage/message_lifecycle.py:43-72`）。
- t0109_code_f0008（minor，`_fetch_flags_for_uids` docstring）：已消除且未回归。docstring 明确同时读取 `X-GM-LABELS`，实现按 capability 追加字段，缺失/截断不写 `labels`（`src/mail_core/providers/imap.py:1248-1301`）。
- t0109_code_f0009（minor，delta delete 逐消息查询）：同意撤回。基线 `4846e00` 的 delete 循环本就按 `page.change` 顺序逐条查 Message/位置并做单条 remaining 查询；本 task 仅将 remaining 收敛为 `remaining_locations([msg.id])`，孤儿路径多一次批量 helper 查询，与既有结构同阶且保持事件顺序（`src/mail_core/sync/delta.py:332-367`），无 AC 失败场景。

### 本轮新发现

### t0109_code_f0010 - 决策文档历史描述与基线不符且存在残缺句

- 严重度：minor
- 锚点：文档与实现/历史不一致（非 AC 失败）
- 位置：`docs/blueprint/decisions/20261130_gmail_projection_snapshot_semantics.md:5`、`:18`
- 问题：`:5` 称“运行时只查 `imap_host` 子串”，但基线 `is_gmail_account` 同时按邮箱域名 `@gmail.com`/`@googlemail.com` 判定（`git show 4846e00:src/mail_core/mail/domain/folder_views.py:45-49`），该表述会把旧身份缺陷错误地描述为仅 host 子串；`:18` 的“reconcile 在最后一批评测账号内 view-only 消息”缺少“评估/并清理”的谓词衔接或标点，读者无法确定 reconcile 在末批是评估还是清理账号内 view-only 消息。决策文档是长期权威，重排版后保留这两处会误导后续迁移/同步实现。
- 建议：把 `:5` 改为“运行时对 host 只查 `imap_host` 子串（邮箱域名仍按 `@gmail.com`/`@googlemail.com` 判定）”；把 `:18` 改成“reconcile 在最后一批评估账号内 view-only 消息，并清理升级前没有新 delete 事件的遗留记录”或等价清晰表述。

### 本轮复核结论

- 本轮新发现：1 条（minor 1，无 critical / important）。
- 未进表的提示：
    - 相对 Round 4 交付代码/测试无变化（所有 `src/`、`tests/` mtime ≤ 07:04:26，早于 Round 4 审查；唯一晚于 Round 4 的交付文件是决策文档 08:04:18），`reviewed_scope` 已绑定当前 worktree `421edd7f88b0e9ae`。
    - 文件过大（本 task 净增且超阈值，按规则仅列路径/行数）：`src/mail_core/providers/imap.py` 1677 行、`src/mail_core/sync/delta.py` 902 行；测试 `tests/mail_core/test_gmail_label_views.py` 635 行、`tests/mail_core/test_t092_orthogonal_folder_lifecycle.py` 745 行。
    - 复杂度提示：`apply_delta_page` 仍高（f002 已撤回，仅提示）；`_parse_gm_labels` 手算 CC ≈ 13，属既有解析器，本 task 只加截断判定。
    - 既有观察仍成立：delta 每页含 labels 时全量重算 view 统计并广播 `folder.stats_updated`；`cleanup_view_only_messages` 在每目录末批执行账号级扫描；迁移大 `IN` 未分批、删除 pending/claimed job 未同步收敛 `sync_request_targets`；runtime/SQL 对 tab/多 `@` 的归一化残差。
    - 门禁文案精度仍成立：`docs/blueprint/testing.md` 的 `-k "test_gmail or test_t109"` 不选中 `tests/mail_core/test_imap_gm_labels.py` 与 t092 新增用例，二者由全量套件覆盖（本轮定向 57 passed 仅覆盖 gmail/t109 选择器）。
    - 本次格式检查：`python3 .repo_template/scripts/md_format.py --check` 仅报既有 review 文档漂移，决策文档无格式漂移；`python3 scripts/check_doc_sensitive.py docs --check` 0 违规。
- 总体判断：前轮 f001–f008 的处置仍以当前 diff 核实闭环，f002/f009 撤回理由成立；相对 Round 4 生产与测试未变，唯一交付变更是决策文档 Markdown 重排（新增 1 条文档 minor），AC 全部 TICK-VALID，判 PASS（本条仅代码轴）。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`RemoteMessageMeta.labels` 三态（`src/mail_core/providers/base.py:44-47`）；IMAP metadata 与旧 UID flag FETCH 均按 `X-GM-EXT-1` 请求 `X-GM-LABELS`，缺失/截断返回 `None`、明确空列表返回 `()`（`src/mail_core/providers/imap.py:567-620`、`:1136-1166`、`:1257-1301`）；metadata upsert 与 delta upsert/flag 三入口共用 `sync_label_view_memberships` 替换成员并驱动 view 统计/outbox（`src/mail_core/sync/metadata.py:62-97`、`:196-251`、`:304-375`，`src/mail_core/sync/delta.py:151-183`、`:327-375`）；本轮定向复跑 `test_gmail or test_t109` 57 passed。
- AC-0002：TICK-VALID，re_verified。`remaining_locations`/`has_physical_location`/`delete_messages_and_emit_removed` 统一物理位置权威（`src/mail_core/mail/storage/message_lifecycle.py:22-80`）；delta delete 与 flag 快照移除最后一个 view 的路径（`src/mail_core/sync/delta.py:297-367`）、reconcile 批删除与末批账号清理（`src/mail_core/sync/reconcile.py:39-93`、`:254-281`）共用；定向 57 passed 覆盖 view-only 删除、另一物理位置保留、升级前 orphan 清理与 `unified_inbox`。
- AC-0003：TICK-VALID，re_verified。`gmail_config_host`/`is_gmail_email`/`is_gmail_account` 只按邮箱域名或精确 host 白名单，`imap_host` 优先并空白回落 `host`（`src/mail_core/mail/domain/folder_views.py:50-78`）；迁移从同一模块导入常量构造谓词（`src/mail_core/db/alembic/versions/20261130_0011_gmail_identity_and_backfill_version.py:35-97`），只转换旧谓词漏判的 host-only 账号并处置 checkpoint/瞬态队列/patrol/stats/位置（`:121-223`），downgrade 可逆（`:226-278`）；diff 未改 0004/0007；迁移用例在定向复跑中通过。
- AC-0004：TICK-VALID，re_verified。`is_label_backfill_complete` 要求时间戳与算法版本同时匹配（`src/mail_core/sync/label_backfill.py:51-55`），运行开始失效版本并保留历史时间戳（`:129-133`），存在失败目录直接返回 failed 不写完成（`:177-184`），全成功才写版本（`:185-190`），CLI 按该 helper 选择默认重跑对象（`src/mail_core/__main__.py:86-114`）；迁移新增版本列且旧时间戳保留（`20261130_0011...py:181-185`）；backfill/CLI 用例在定向复跑中通过。
- AC-0005：TICK-VALID，re_verified。默认重放全部目录；`upsert_messages` 先查 (account, remote_id) 与 (message, folder) 再增删，view 成员由完整快照集合替换（`src/mail_core/sync/metadata.py:118-251`），重跑不产生重复 `message_locations`；`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后唯一 location 数不变且失败目录补齐，定向 57 passed。
- AC-0006：TICK-VALID，trust_prior。依赖实施侧官方 runner 全量 PG 工件 `.scratch/test_runs/cb8e1ca8f96e4c7ab478febbebeef7fd/junit.xml`（2516 collected / 2514 passed / 0 failed / 2 skipped / exit 0，mtime 07:45:53，晚于全部源码/测试 mtime 07:04:26）与 `test_cmd` / 黑盒记录；本轮独立复跑定向 `test_gmail or test_t109` 57 passed（`.scratch/test_runs/e1d0b26c261541c69ca390437e970a6d/junit.xml`，mtime 08:09:21），未独立重跑全量与模板/前端/桌面/敏感扫描/黑盒门禁。

coverage = 5 / 6

verdict: PASS
