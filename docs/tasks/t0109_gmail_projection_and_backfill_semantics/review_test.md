# Task review t109（reviewer_focus: 测试）

- task：`t109_gmail_projection_and_backfill_semantics`
- spec：`docs/tasks/t109_gmail_projection_and_backfill_semantics/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：1
- reviewed_at：2026-12-01T01:30:16+08:00

reviewed_scope: 806d845cfe731033

## Findings

### t0109_test_f0001 - AC-0001 通知收敛断言不可区分，移除阶段不通知仍会绿

- 严重度：important
- 锚点：AC-0001「更新通知与统计同步收敛」
- 位置：`tests/mail_core/test_gmail_label_views.py:339`（唯一 outbox 断言）、`tests/mail_core/test_gmail_label_views.py:357`（`test_delta_old_uid_label_snapshot_updates_view_and_notifications` 无任何通知断言）
- 问题：tri-state 测试在 `:323` 先以 `apply(("\\Important",))` 添加成员（该次 apply 已为 important view 产出 `folder.stats_updated`），随后 `:331` 执行 `apply(())` 清除，`:339-344` 只断言“存在一条 folder_id=important 的 `folder.stats_updated`”。即使实现删除阶段完全不发通知，添加阶段留下的事件也能让断言通过；`:336-338` 的统计断言读取的是 `view_stats()` 现场派生值（`src/mail_core/mail/application/queries.py` 的 `view_stats`），也不依赖删除阶段的通知/统计重算。delta 测试名称承诺 notifications，但 `:357-447` 只断言 MessageLocation 与派生统计。结果：AC-0001 明确要求的“更新通知同步收敛”没有可区分移除阶段的验证。
- 建议：在清除前记录该账号 `folder.stats_updated` 的最大 id/条数，清除后断言对其新增一条（或直接以预置成员开始，只执行清除再断言事件）；delta 标签变化后同样断言 `message.upserted`（payload 含该 message id）与 view 的 `folder.stats_updated` 事件。

### t0109_test_f0002 - AC-0001 三态中仅“空列表”态具备协议 stub 到生产入口的整链覆盖

- 严重度：minor
- 锚点：AC-0001「三态均有协议 stub 到生产入口的验证」
- 位置：`tests/mail_core/test_gmail_label_views.py:296`（tri-state）、`tests/mail_core/test_gmail_label_views.py:346`（None 在清除后应用）、`tests/mail_core/test_imap_gm_labels.py:117`（未提供态止于 DTO）、`tests/mail_core/test_imap_gm_labels.py:84`（包含标签态止于 metadata 解析）
- 问题：只有空列表态由 `test_gmail_label_views.py:450-496` 完整走协议 stub → `apply_delta_page`。未提供/截断态在协议层仅断言 `changes[0].flags` 不含 labels；其存储保留由手工构造 DeltaChange（`test_gmail_label_views.py:427-447`）覆盖；metadata 入口的 None 态又在成员已清除后应用（`:346`），无法区分 None 与 ()。如果 Gmail metadata 协议响应缺少 X-GM-LABELS 时被错误映射为 ()，现有测试不会失败。
- 建议：补一条 metadata/delta 协议 stub 响应（无 X-GM-LABELS 或截断），在已有 Important 成员的前提下经 `apply_metadata_page`/`apply_delta_page` 落到存储断言保留成员；再用含标签响应断言添加/替换，形成三态整链。

### t0109_test_f0003 - 迁移测试未验证存活消息在聚合目录中的旧位置被清理

- 严重度：minor
- 锚点：AC-0003「已有账号经迁移后目录为 view/container 语义……已有位置/统计保持可用」及任务范围「明确 checkpoint、队列、已有位置/统计的处置」
- 位置：`tests/mail_core/test_t109_gmail_identity_migration.py:232`
- 问题：`kept` 消息同时有 `g_all` 与 `g_inbox` 位置，升级后只断言 `message_locations WHERE message_id=kept` 至少一条存在（`:238-241`），未断言 `g_all`/`g_important` 这些已转 view 的旧位置被删除。若实现只删除孤儿消息的位置而保留存活消息的聚合目录位置，该测试仍通过，Important/All Mail 会残留成员。
- 建议：断言升级后 `message_locations` 对 `kept` 在 `g_all`（及可加 seed 的 `g_important`）上为空，同时保留 `g_inbox` 位置；可选补一条非 pending/claimed 的 worker_jobs 记录验证历史未被迁移删除。

## 结论

- 前轮 finding 复核：不适用（Round 1）。
- 改测方向复核：无迁就实现的改测。`test_backfill_all_folders_failing_is_incomplete` / `test_backfill_partial_folder_failure_is_incomplete` 将旧断言 `completed` 改为 `failed` 并无完成标记，是 AC-0004 明确要求的语义反转；`_parse_gm_labels` 缺失扩展由 `()` 改为 `None` 是 AC-0001 三态规格驱动；两者均非实现驱动。
- 本轮新发现：3 条（important 1、minor 2）。
- 未进表的提示：审查期重跑了全量门禁：后端 `scripts/run-mail-core-tests.sh run` 2512 passed / 2 skipped（`/dev/shm` 不可写、OAuth 集成需显式模式），t109 相关定向 30 passed；模板 contract 389 passed / 1 skipped；前端 `npm test` 661 passed + tsc + build；桌面 `npm test` 通过（OAuth 集成按环境跳过）；敏感文档扫描 0 违规、`export_openapi.py --check` 与前端 `openapi:check`/`css:check` 通过、blackbox E2E 29 passed。前端 `MessageReader` 用例在与后端全量并行时曾超时失败一次，按门禁命令单独复跑通过，与本 task 改动无关，属于并行门禁稳定性观察。迁移测试还可补本地化 remote id（`[Gmail]/所有邮件` 等）和已被 0004/0007 覆盖账号的排除用例。
- 总体判断：AC-0001 的“更新通知同步收敛”缺少有效测试，构成阻断；其余 AC 的核心行为与门禁均有可信证据。FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。tri-state 的事件存在性断言可被添加阶段事件满足，delta 测试无通知断言；未提供态与包含标签态的协议 stub→生产入口仅分段覆盖。
- AC-0002：TICK-VALID，re_verified。`test_t109_delta_delete_removes_message_when_only_view_location_remains`、`test_t109_delta_delete_keeps_message_with_another_physical_location`、`test_t109_reconcile_cleans_pre_upgrade_view_only_messages`、`test_t109_reconcile_delete_cleans_view_only_remainder` 断言消息删除/保留、`message.removed` 与 `unified_inbox`，定向与全量 PG 门禁通过。
- AC-0003：TICK-VALID，re_verified。`test_gmail_identity_uses_exact_host_or_domain_not_substring`、`test_host_only_gmail_account_discovers_aggregate_labels_as_views`、`test_t109_migration_converts_host_only_gmail_and_disposes_view_state` 覆盖 host-only 正例、notgmail 负例、迁移 view/container、checkpoint/队列/stats 处置与 downgrade；diff 未改 0004/0007。
- AC-0004：TICK-VALID，re_verified。`test_backfill_all_folders_failing_is_incomplete`、`test_backfill_partial_folder_failure_is_incomplete`、`test_backfill_legacy_completion_without_version_reruns_by_default`、`test_legacy_completion_record_without_algorithm_version_reruns` 与迁移测试断言版本 NULL/时间戳保留，覆盖失败不完成、旧记录默认重跑。
- AC-0005：TICK-VALID，re_verified。`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后 3 个唯一 `message_locations` 且失败目录补齐。
- AC-0006：TICK-VALID，re_verified。全量后端 PG 2512 passed/2 skipped，定向 30 passed；`test_cmd` 各项（模板 contract、前端测试/类型/构建、桌面测试、敏感扫描）与 `blackbox_verify`（29 passed）均在本轮通过。

coverage = 5 / 6

verdict: FAIL

## Round 2 (2026-12-01T05:29:20+08:00)

reviewed_scope: 4811c447413d37d1

### 前轮 finding 复核

- t0109_test_f0001：已消除。`tests/mail_core/test_gmail_label_views.py:338` 在清除前记录 `max(OutboxEvent.id)`，`:348-353` 断言清除后新增 `folder.stats_updated`（`folder_id=important`）；delta 用例 `:390` 记录水位，`:415-427` 断言新增 `message.upserted`（payload 含该 message id）和 important 的 `folder.stats_updated`。移除阶段不通知即失败，不再能被添加阶段事件满足。
- t0109_test_f0002：已消除。`tests/mail_core/test_gmail_label_views.py:523` 新增原始 IMAP FETCH 字节 → `_parse_gm_labels` / `_parse_message_meta_from_fetch` → `apply_metadata_page` 的三态整链（缺标签保留、完整快照不含 Important 清除、含 Important 重新加入）；`:474` 的 delta 协议 stub 覆盖空快照清除；`tests/mail_core/test_imap_gm_labels.py:20` 覆盖缺失/截断 → `None`、明确空列表 → `()`。
- t0109_test_f0003：已消除。`tests/mail_core/test_t109_gmail_identity_migration.py:255-269` 断言存活消息在已转 view 的 `g_all`/`g_important` 旧位置被删除、`g_inbox` 位置保留；`:237-240` 断言历史 done 任务未被误删。

### 本轮新发现

无。

### 改测方向复核

无迁就实现的改测。Round 2 仅新增上述修复用例；Round 1 已判定的 `_parse_gm_labels` 缺失返回 `None` 与回填失败不再写完成标记均为 AC-0001/AC-0004 规格驱动的语义反转，不是实现驱动。

### 未进表的提示

- 可选覆盖扩展：`cleanup_view_only_messages` 在 reconcile 路径上没有「view + 另一物理位置共存时保留」的直接断言（delta 路径已覆盖该不变量）；AC-0001 的列表侧可再直接断言标签移除后的 `unified_inbox`（现以 view location + 统计收敛断言）。
- 独立复跑：定向 `test_gmail or test_t109` 56 passed；全量复跑在 1520 passed / 0 failed 后因工具 30 分钟上限与并发 worktree 负载被中断，非产品失败。AC-0006 的全量通过依据为官方 runner 隔离项目运行产物（`2515 collected / 2513 passed / 2 skipped / exit 0`，源与测试文件 mtime 均早于该运行，临时隔离补丁已恢复，`git status` 无 scripts 改动）。

### 总体判断

前轮 1 important + 2 minor 均已在测试中真实闭环，本轮无新 finding；全部 AC 打勾有可信证据，PASS。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_label_snapshot_tri_state_replaces_and_clears_view_membership`、`test_delta_old_uid_label_snapshot_updates_view_and_notifications`、`test_metadata_protocol_stub_tri_state_preserves_clears_and_adds_membership`、`test_old_uid_imap_fetch_stub_drives_label_membership_removal` 覆盖三态存储收敛与移除阶段通知；定向与全量产物中均通过。
- AC-0002：TICK-VALID，re_verified。`test_t109_delta_delete_removes_message_when_only_view_location_remains`、`test_t109_delta_delete_keeps_message_with_another_physical_location`、`test_t109_reconcile_cleans_pre_upgrade_view_only_messages`、`test_t109_reconcile_delete_cleans_view_only_remainder` 断言消息删除/保留、`message.removed` 与 `unified_inbox` 结果。
- AC-0003：TICK-VALID，re_verified。`test_gmail_identity_uses_exact_host_or_domain_not_substring`、`test_host_only_gmail_account_discovers_aggregate_labels_as_views`、`test_t109_migration_converts_host_only_gmail_and_disposes_view_state` 覆盖 host-only 正例、notgmail 负例、运行时与迁移边界、view/container 转换及 checkpoint/队列/位置/统计处置与 downgrade；diff 未改 0004/0007。
- AC-0004：TICK-VALID，re_verified。`test_backfill_all_folders_failing_is_incomplete`、`test_backfill_partial_folder_failure_is_incomplete`、`test_backfill_writes_historical_label_location_and_marks_completion`、`test_backfill_legacy_completion_without_version_reruns_by_default`、`test_legacy_completion_record_without_algorithm_version_reruns` 与迁移测试断言失败不完成、版本写入、旧记录默认重跑且历史时间戳保留。
- AC-0005：TICK-VALID，re_verified。`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后 3 个唯一 `message_locations`、失败目录补齐且完成状态写入。
- AC-0006：TICK-VALID，trust_prior。依赖实施侧官方 runner 全量 PG 产物（`1cf47fd2...`：2515 collected / 2513 passed / 2 skipped / exit 0，隔离 compose 项目，源与测试 mtime 早于该运行）；reviewer 独立重跑定向套件 56 passed，未能独立完成全量重跑。

coverage = 5 / 6

verdict: PASS

## Round 3 (2026-12-01T07:02:52+08:00)

reviewed_scope: 7c56fb41169deda7

### 前轮 finding 复核

- t0109_test_f0001：已消除且仍成立。`tests/mail_core/test_gmail_label_views.py:338-353` 在清除前记录 `max(OutboxEvent.id)`，只接受清除后新增的 important `folder.stats_updated`；`tests/mail_core/test_gmail_label_views.py:390-427` 在 delta 移除后断言新增 `message.upserted`（payload 含该 message id）与 view 统计事件，移除阶段不通知会失败。
- t0109_test_f0002：已消除且仍成立。`tests/mail_core/test_gmail_label_views.py:523-587` 用原始 IMAP FETCH 字节经 `_parse_gm_labels`、`_parse_message_meta_from_fetch` 到 `apply_metadata_page` 覆盖缺标签保留、完整空快照清除、含 Important 重新加入；`tests/mail_core/test_imap_gm_labels.py:20-22` 断言缺失/截断为 `None`、明确空列表为 `()`；delta 侧 `test_old_uid_imap_fetch_stub_drives_label_membership_removal` 覆盖旧 UID FETCH 到存储移除。
- t0109_test_f0003：已消除且仍成立。`tests/mail_core/test_t109_gmail_identity_migration.py:248-265` 断言存活消息在已转 view 的 `g_all`/`g_important` 旧位置被删除、`g_inbox` 位置保留；`:229-240` 断言历史 done 任务未被误删。
- Round 2 零 finding，无需复核项；Round 2 的 code finding 不由测试轴复核，其中 f006 对应的新 PG 回归用例已纳入本轮范围。

### 本轮新发现

无。

### 改测方向复核

无迁就实现的改测。本轮唯一新增是 `tests/mail_core/test_gmail_label_views.py:590` 的纯增量回归用例 `test_label_removal_on_view_only_legacy_message_deletes_the_message`：把 legacy view-only 消息与 `labels=()` 的 delta flag 送入生产 `apply_delta_page`，断言消息删除、`message.removed` 事件 payload 与 Important `unified_inbox` 清空，直接触达 `src/mail_core/sync/delta.py:303-322` 的零物理位置删除分支；Round 1 已判定的回填完成语义反转与 `_parse_gm_labels` 缺失返回 `None` 仍由 AC-0004/AC-0001 规格驱动，不是实现驱动。

### 未进表的提示

- 可选覆盖扩展：flag 标签移除但仍有物理位置时可直接断言 Message 存活且无 `message.removed`（现由 `message.upserted` 事件断言与 metadata 路径间接覆盖）；运行时负例可补邮件域名 `user@notgmail.com`；迁移夹具可补 host 大小写/尾点归一化及已被 0004/0007 识别账号的排除。均为可选扩展，非阻断。
- 独立复验：定向 `-k "test_gmail or test_t109"` 57 passed（含本轮新增用例与迁移用例）；独立全量 `scripts/run-mail-core-tests.sh run` 在 30 分钟工具上限内跑到 1983 passed / 0 failed 后中断；实施侧全量产物 `.scratch/test_runs/32fb24857da5425cb3540f56cd42f6fa` 为 2516 collected / 2514 passed / 2 skipped（摘要 mtime 06:24 晚于最新源码/测试 mtime 05:31，脚本无隔离补丁残留），`test_cmd` 与 blackbox 29 passed 依赖实施侧证据。

### 总体判断

前轮 1 important + 2 minor 均保持闭环；本轮新增 PG 回归用例真实触达生产删除分支，无新 finding；全部 AC 打勾有可信证据，PASS。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_label_snapshot_tri_state_replaces_and_clears_view_membership`、`test_delta_old_uid_label_snapshot_updates_view_and_notifications`、`test_metadata_protocol_stub_tri_state_preserves_clears_and_adds_membership`、`test_old_uid_imap_fetch_stub_drives_label_membership_removal` 覆盖三态存储收敛与移除阶段通知，定向 PG 复跑通过。
- AC-0002：TICK-VALID，re_verified。`test_t109_delta_delete_removes_message_when_only_view_location_remains`、`test_t109_delta_delete_keeps_message_with_another_physical_location`、`test_t109_reconcile_cleans_pre_upgrade_view_only_messages`、`test_t109_reconcile_delete_cleans_view_only_remainder` 与新增 `test_label_removal_on_view_only_legacy_message_deletes_the_message` 断言消息删除/保留、`message.removed`、view 位置清理及 `unified_inbox` 结果。
- AC-0003：TICK-VALID，re_verified。`test_gmail_identity_uses_exact_host_or_domain_not_substring`、`test_host_only_gmail_account_discovers_aggregate_labels_as_views` 覆盖 host-only 正例与 notgmail 负例；`test_t109_migration_converts_host_only_gmail_and_disposes_view_state` 覆盖迁移 view/container 转换、checkpoint/队列/位置/统计处置与 downgrade；迁移文件导入运行时 host/domain 常量，diff 未改 0004/0007。
- AC-0004：TICK-VALID，re_verified。`test_backfill_all_folders_failing_is_incomplete`、`test_backfill_partial_folder_failure_is_incomplete`、`test_backfill_writes_historical_label_location_and_marks_completion`、`test_backfill_legacy_completion_without_version_reruns_by_default`、`test_legacy_completion_record_without_algorithm_version_reruns` 与迁移测试断言失败不写完成标记、版本写入、旧记录默认重跑且历史时间戳保留。
- AC-0005：TICK-VALID，re_verified。`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后 3 个唯一 `message_locations`、失败目录补齐且完成状态写入。
- AC-0006：TICK-VALID，trust_prior。依赖实施侧官方 runner 全量产物（`32fb24857da5425cb3540f56cd42f6fa`：2516 collected / 2514 passed / 2 skipped）与 `test_cmd`、blackbox 29 passed 证据；reviewer 独立复跑定向套件 57 passed，独立全量在 30 分钟工具上限内 1983 passed / 0 failed 后中断，未能独立完成全量。

coverage = 5 / 6

verdict: PASS

## Round 4 (2026-12-01T07:59:26+08:00)

reviewed_scope: e6504f16182735b1

### 前轮 finding 复核

- t0109_test_f0001：已消除且仍成立。`tests/mail_core/test_gmail_label_views.py:338` 在清除前记录 `max(OutboxEvent.id)`，`:349-353` 只接受清除后新增的 important `folder.stats_updated`；delta 用例 `:390` 记录水位，`:415-427` 断言新增 `message.upserted`（payload 含该 message id）与 important 统计事件，移除阶段不通知会失败。
- t0109_test_f0002：已消除且仍成立。`tests/mail_core/test_gmail_label_views.py:523` 用原始 IMAP FETCH 字节经 `_parse_gm_labels`、`_parse_message_meta_from_fetch` 到 `apply_metadata_page` 覆盖缺标签保留、完整空快照清除、含 Important 重新加入；`tests/mail_core/test_imap_gm_labels.py:20-22` 断言缺失/截断为 `None`、明确空列表为 `()`；`:474` 的旧 UID FETCH stub 覆盖协议到存储移除。
- t0109_test_f0003：已消除且仍成立。`tests/mail_core/test_t109_gmail_identity_migration.py:248-265` 断言存活消息在已转 view 的 `g_all`/`g_important` 旧位置被删除、`g_inbox` 位置保留；`:229-240` 断言历史 done 任务未被误删。
- Round 3 无新 finding，无复核项。

### 本轮新发现

无。

### 改测方向复核

无。相对 Round 3 测试文件未改动（最新测试 mtime 05:31，早于本轮）；`src/mail_core/sync/reconcile.py` 与 `src/mail_core/mail/storage/message_lifecycle.py` 只收敛 reconcile 批量删除实现，测试预期未随之调整。Round 1 已判定的回填 `completed -> failed` 与 `_parse_gm_labels` 缺失返回 `None` 仍由 AC-0004/AC-0001 规格驱动，不是实现驱动。

### 未进表的提示

- 可选覆盖扩展：reconcile 批量删除收敛后，`test_t109_reconcile_*` 断言消息删除/`message.removed`，但未直接断言 affected view 的 `folder.stats_updated` 与 `unified_inbox`；AC-0002 未要求 reconcile 统计事件，且消息删除已使视图不再返回，属可选扩展，非阻断。
- 独立复验：`scripts/run-mail-core-tests.sh run -k "test_gmail or test_t109 or test_reconcile_delete_batch"` 58 passed；官方 runner 全量产物 `.scratch/test_runs/cb8e1ca8f96e4c7ab478febbebeef7fd` 为 2516 collected / 2514 passed / 2 skipped（run 开始 07:06:57，晚于最新源码 mtime 07:04:26；skip 为 `/dev/shm` 不可写与 Electron OAuth 显式模式）；本轮另跑模板 contract 389 passed / 1 skipped、敏感扫描 0 违规。前端/桌面构建与 blackbox 29 passed 依赖实施侧证据，本轮未独立重跑。

### 总体判断

前轮 1 important + 2 minor 保持闭环；相对 Round 3 仅生产 reconcile 批量删除实现收敛，测试未变且定向复跑与全量产物均通过，无新 finding；全部 AC 打勾成立，PASS。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_label_snapshot_tri_state_replaces_and_clears_view_membership`、`test_delta_old_uid_label_snapshot_updates_view_and_notifications`、`test_metadata_protocol_stub_tri_state_preserves_clears_and_adds_membership`、`test_old_uid_imap_fetch_stub_drives_label_membership_removal` 覆盖三态存储收敛与移除阶段通知，定向 PG 复跑通过。
- AC-0002：TICK-VALID，re_verified。`test_t109_delta_delete_removes_message_when_only_view_location_remains`、`test_t109_delta_delete_keeps_message_with_another_physical_location`、`test_t109_reconcile_cleans_pre_upgrade_view_only_messages`、`test_t109_reconcile_delete_cleans_view_only_remainder` 与 `test_label_removal_on_view_only_legacy_message_deletes_the_message` 断言消息删除/保留、`message.removed`、view 位置清理及 `unified_inbox` 结果。
- AC-0003：TICK-VALID，re_verified。`test_gmail_identity_uses_exact_host_or_domain_not_substring`、`test_host_only_gmail_account_discovers_aggregate_labels_as_views` 覆盖 host-only 正例与 notgmail 负例；`test_t109_migration_converts_host_only_gmail_and_disposes_view_state` 覆盖迁移 view/container 转换、checkpoint/队列/位置/统计处置与 downgrade；迁移文件导入运行时 host/domain 常量，diff 未改 0004/0007。
- AC-0004：TICK-VALID，re_verified。`test_backfill_all_folders_failing_is_incomplete`、`test_backfill_partial_folder_failure_is_incomplete`、`test_backfill_writes_historical_label_location_and_marks_completion`、`test_backfill_legacy_completion_without_version_reruns_by_default`、`test_legacy_completion_record_without_algorithm_version_reruns` 与迁移测试断言失败不写完成标记、版本写入、旧记录默认重跑且历史时间戳保留。
- AC-0005：TICK-VALID，re_verified。`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后 3 个唯一 `message_locations`、失败目录补齐且完成状态写入。
- AC-0006：TICK-VALID，trust_prior。依赖官方 runner 全量产物 `.scratch/test_runs/cb8e1ca8f96e4c7ab478febbebeef7fd`（2516 collected / 2514 passed / 2 skipped，run 开始时间晚于最新源码 mtime）与实施侧 `test_cmd`、blackbox 29 passed 证据；本轮独立复跑定向套件 58 passed、模板 contract 与敏感扫描通过，未独立完成全量 PG 与前端/桌面/blackbox 重跑。

coverage = 5 / 6

verdict: PASS

## Round 5 (2026-12-01T08:14:30+08:00)

reviewed_scope: 421edd7f88b0e9ae

### 前轮 finding 复核

- t0109_test_f0001：保持已消除。`tests/mail_core/test_gmail_label_views.py:338` 在清除前记录 `max(OutboxEvent.id)`，`:348-353` 只接受清除后新增的 important `folder.stats_updated`；delta 用例 `:390-427` 在标签移除后断言新增 `message.upserted`（payload 含该 message id）与 important 统计事件。测试文件本轮未改，移除阶段不通知仍会失败。
- t0109_test_f0002：保持已消除。`tests/mail_core/test_gmail_label_views.py:523-587` 用原始 IMAP FETCH 字节经 `_parse_gm_labels`、`_parse_message_meta_from_fetch` 到 `apply_metadata_page` 覆盖缺标签保留、完整空快照清除、含 Important 重新加入；`tests/mail_core/test_imap_gm_labels.py:20-22` 断言缺失/截断为 `None`、明确空列表为 `()`；旧 UID 协议 stub `tests/mail_core/test_gmail_label_views.py:474-521` 覆盖 FETCH 标签到存储移除。
- t0109_test_f0003：保持已消除。`tests/mail_core/test_t109_gmail_identity_migration.py:255-265` 断言存活消息在已转 view 的 `g_all`/`g_important` 旧位置被删除、`g_inbox` 位置保留；`:239-240` 断言历史 done 任务未被误删。
- Round 4 测试轴无新 finding，无复核项。f009 属 code 轴性能 minor，撤回理由已由实施侧登记在 `docs/tasks/t109_gmail_projection_and_backfill_semantics/progress.md`，测试轴不重复裁决。

### 本轮新发现

无。

### 改测方向复核

无。相对 Round 4 的交付树变化只有 `docs/blueprint/decisions/20261130_gmail_projection_snapshot_semantics.md` 的 Markdown 格式（mtime 08:04:18）；全部 `src/` 与 `tests/` 文件 mtime 不晚于 07:04:26 / 05:31:35，早于 Round 4 审阅（07:59:26），测试文件未改动，不存在迁就实现的改测。Round 1 已判定的回填 `completed -> failed` 与 `_parse_gm_labels` 缺失返回 `None` 仍由 AC-0004/AC-0001 规格驱动。

### 未进表的提示

- 独立复跑：后端定向 `-k "test_gmail or test_t109 or test_reconcile_delete_batch or test_label_backfill or test_backfill"` 67 passed；模板 contract 389 passed / 1 skipped；前端 vitest 661 passed + `tsc -b` + build 通过；桌面 `npm test` exit 0（OAuth 集成按环境跳过）；敏感扫描 0 违规；黑盒 `npm --prefix src/frontend run test:e2e` 29 passed。
- 全量 PG 依据：官方 runner 工件 `.scratch/test_runs/cb8e1ca8f96e4c7ab478febbebeef7fd` 为 2516 collected / 2514 passed / 0 failed / 2 skipped / exit 0，运行起点 07:06:57 晚于全部 `src/` / `tests/` mtime（最大 07:04:26）；该工件落在当前产线与测试树上，本轮未独立重跑全量。
- 可选覆盖扩展：reconcile 路径未直接断言「view + 另一物理位置共存时保留」（delta 路径已覆盖）；`label_backfill_version` 非 NULL 旧值仅由 helper 等值比较隐含，无独立用例；运行时可补邮箱域名负例 `user@notgmail.com`。均为可选扩展，非阻断。

### 总体判断

前轮 1 important + 2 minor 保持闭环；相对 Round 4 仅决策文档格式变化，产线与测试未变；定向套件、`test_cmd`、黑盒与官方全量工件一致通过，无新 finding；全部 AC 打勾成立，PASS。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_label_snapshot_tri_state_replaces_and_clears_view_membership`、`test_delta_old_uid_label_snapshot_updates_view_and_notifications`、`test_metadata_protocol_stub_tri_state_preserves_clears_and_adds_membership`、`test_old_uid_imap_fetch_stub_drives_label_membership_removal` 覆盖三态存储收敛与移除阶段通知，定向 PG 复跑 67 passed，且全部在官方全量工件中通过。
- AC-0002：TICK-VALID，re_verified。`test_t109_delta_delete_removes_message_when_only_view_location_remains`、`test_t109_delta_delete_keeps_message_with_another_physical_location`、`test_t109_reconcile_cleans_pre_upgrade_view_only_messages`、`test_t109_reconcile_delete_cleans_view_only_remainder` 与 `test_label_removal_on_view_only_legacy_message_deletes_the_message` 断言消息删除/保留、`message.removed`、view 位置清理及 `unified_inbox` 结果。
- AC-0003：TICK-VALID，re_verified。`test_gmail_identity_uses_exact_host_or_domain_not_substring`、`test_host_only_gmail_account_discovers_aggregate_labels_as_views` 覆盖 host-only 正例与 notgmail 负例；`test_t109_migration_converts_host_only_gmail_and_disposes_view_state` 覆盖迁移 view/container 转换、checkpoint/队列/位置/统计处置与 downgrade；迁移文件导入运行时 host/domain 常量，diff 未改 0004/0007。
- AC-0004：TICK-VALID，re_verified。`test_backfill_all_folders_failing_is_incomplete`、`test_backfill_partial_folder_failure_is_incomplete`、`test_backfill_writes_historical_label_location_and_marks_completion`、`test_backfill_legacy_completion_without_version_reruns_by_default`、`test_legacy_completion_record_without_algorithm_version_reruns` 与迁移测试断言失败不写完成标记、版本写入、旧记录默认重跑且历史时间戳保留。
- AC-0005：TICK-VALID，re_verified。`test_backfill_partial_rerun_is_idempotent_and_finishes_failed_folder` 断言两轮后 3 个唯一 `message_locations`、失败目录补齐且完成状态写入。
- AC-0006：TICK-VALID，trust_prior。依赖官方 runner 全量 PG 工件 `.scratch/test_runs/cb8e1ca8f96e4c7ab478febbebeef7fd`（2516 collected / 2514 passed / 0 failed / 2 skipped / exit 0，运行起点晚于全部源码/测试 mtime）；本轮独立复跑后端定向 67 passed、模板 contract、前端 vitest/tsc/build、桌面测试、敏感扫描与黑盒 29 passed，未独立完成全量 PG 重跑。

coverage = 5 / 6

verdict: PASS
