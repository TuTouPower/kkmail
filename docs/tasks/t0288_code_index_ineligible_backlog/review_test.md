# Task review t0288（reviewer_focus: 测试）

- task：`t0288_code_index_ineligible_backlog`
- spec：`docs/tasks/t0288_code_index_ineligible_backlog/task.md`
- diff_anchor：`5fcede9efb8160ee3d4bcefa06f77aaee6acfc3f`
- target：`git diff 5fcede9efb8160ee3d4bcefa06f77aaee6acfc3f`
- round：1
- reviewed_at：2027-01-02T08:17:06+08:00

reviewed_scope: 26eecd99b5b53fbb

## Findings

### t0288_test_f0001 - 零有效位置邮件与大量缺失/失效目录积压缺少断言

- 严重度：minor
- 锚点：AC-0001
- 位置：`tests/mail_core/test_verification_pending_eligibility.py:117`（`test_ineligible_backlog_does_not_enter_pending_index_or_scan_plan`）
- 问题：AC-0001 明确列出「缺失/不可展示目录或没有有效位置」的 `has_code IS NULL` 邮件退出待办，并要求构造大量「此类」历史积压验证规模关系。首个测试的 300 条积压全部来自停用账号，缺失目录只在第二个测试中以单行出现，`diagnostic` 断言仅覆盖待办集合；整套测试没有任何邮件处于「没有任何 `message_locations` 行」或「仅存在非有效角色位置（如 drafts/sent）」的状态并被断言 `scan_eligible` 为 false、`has_pending` 为 false 或不计入索引扫描。当前实现下无位置邮件依赖列默认值 `false`，该默认值回归（例如改为 true 且无位置不再触发刷新）不会被现有用例捕获。
- 建议：在积压样本中混入若干无 `MessageLocation` 的邮件与缺失目录/非有效角色邮件，随后断言 `_pending_ids`、`has_pending`、`index_pending` 批次计数与 EXPLAIN 索引扫描行均不包含它们。

### t0288_test_f0002 - 账号删除级联路径与维护副作用缺少验证

- 严重度：minor
- 锚点：AC-0005
- 位置：`tests/mail_core/test_verification_pending_eligibility.py:192`、`tests/mail_core/test_verification_codes.py:489`
- 问题：AC-0005 要求账号启停及删除后待办集合与索引一致，并要求维护过程不请求远端、不修改已读/星标/文件夹、不触发清理或配额变化。新测试覆盖了消息创建、位置增删改、目录角色/状态变化、目录删除和账号启停，但未覆盖「删除带邮件与位置的账号」路径；既有 `test_delete_account_emits_removal_event` 删除的是空账号，不经过消息/位置级联与相关触发器。新触发器路径也未断言 `is_read`、星标、远端操作、blob 清理或配额无变化（仅既有 `test_historical_folder_pages_updates_and_mixed_locations` 对旧路径断言了已读与 `RemoteOperation`）。
- 建议：在第二个测试末尾创建带邮件/位置的账号并删除，断言其邮件与位置消失且无残留待办；同时在这些状态变化前后断言已读/星标字段、`RemoteOperation` 记录与配额/清理表未被修改。

### t0288_test_f0003 - 位置新增/移动路径的资格恢复未证明可被识别并进入验证码目录

- 严重度：minor
- 锚点：AC-0002
- 位置：`tests/mail_core/test_verification_pending_eligibility.py:208`、`tests/mail_core/test_verification_pending_eligibility.py:244`
- 问题：AC-0002 要求邮件新增/移入 `inbox`/`archive`/`other`/`junk` 有效位置后，无需修改主题/摘要/正文即可被下一次待办检索处理且结果出现在验证码目录。新测试中通过位置新增/移动恢复资格的 `trash_only`、`multi` 主题均为「普通通知」且无正文验证码，索引后只能得到 `has_code=False`，因此只验证了待办成员变化，未验证这些路径处理后结果进入验证码目录；`archive` 与 `junk` 位置在该文件中也未作为资格恢复或资格丧失的触发路径出现。当前端到端目录结果只在目录状态恢复路径（`checked`）与账号启用路径（`eligible`）被验证。
- 建议：把位置移动/新增用例中的邮件改为含验证码主题或摘要（保持邮件内容不被修改），在恢复后执行 `index_pending` 并断言 `code_page` 返回对应验证码；补充 `archive`/`junk` 角色至少各一条位置变化断言。

## 结论

- 前轮 finding 复核：无（首轮）。
- 改测方向复核：无迁就实现的改测。`tests/mail_core/test_baseline_unit.py:57` 将未来日期常量由 `20270101_0001` 调整为 `20991231_0001`，原因是 head 升至 `20270102_0009` 后原值不再大于全部 head，断言条件与意图未变；未发现删除、跳过、反转或弱化既有断言，也未删除现有测试。
- 本轮新发现：3 条（0 条 critical、0 条 important、3 条 minor：`t0288_test_f0001`、`t0288_test_f0002`、`t0288_test_f0003`）
- 未进表的提示：
    1. `tests/mail_core/test_verification_pending_eligibility.py:304` 的 `processed >= 1` 可收紧为精确待办条数；其后 `not has_pending` 与 `code_page` 精确断言已保证失败不被掩盖，故不计 finding。
    2. 黑盒证据 `.scratch/e2e_t0288/full_stack_final.log` 为真实 FastAPI、Worker、PostgreSQL、IMAP 与 Chromium 的 17 项通过记录，其中验证码目录用例覆盖了本次查询改动后的目录读写、打开原信与刷新恢复遮码；该真实栈未构造不合格积压样本，本次目标主体由真实隔离 PostgreSQL 集成测试与迁移往返测试支撑。证据文件均存在且与改动相关，未发现 mock/jsdom 冒充黑盒。
    3. `tests/mail_core/test_verification_pending_eligibility.py:379` 硬编码 `20270102_0009`，下一次新增迁移 bump head 时需同步更新，属预期维护点。
    4. 全部新测试基于真实 PostgreSQL 触发器、部分索引与 `EXPLAIN` 断言，无内部函数 mock 或恒真断言；`_index_scan_actual_rows` 解析实际执行计划，若未命中目标部分索引会直接失败。
- 总体判断：实现交付的测试真实触达生产查询、触发器与迁移，打勾 AC 均有有效测试支撑；仅剩 3 条非阻断覆盖缺口，可 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_ineligible_backlog_does_not_enter_pending_index_or_scan_plan` 在隔离 PG 构造 300 条停用账号积压 + 废纸篓 + 合格待办，断言部分索引定义含 `scan_eligible`、`EXPLAIN (ANALYZE)` 命中 `ix_messages_codes_pending` 且扫描行不超过合格规模、批次只处理 1 条合格邮件且目录只返回合格结果；`test_pending_eligibility_tracks_account_location_folder_and_invalidation_changes` 覆盖缺失目录与废纸篓退出待办。
- AC-0002：TICK-VALID，re_verified。同文件第二测试覆盖账号停用/启用、位置新增/删除/移动、目录 `missing`→`active`、目录角色变化后的待办成员变化与恢复后 `index_pending` 处理，`checked` 与 `eligible` 结果出现在 `code_page`；恢复路径未改主题/摘要/正文，资格丧失后 `has_pending` 为 false 且合格邮件仍可处理。
- AC-0003：TICK-VALID，re_verified。既有 `test_background_index_priority_eligibility_and_restart_progress`、`test_invalidation_covers_metadata_body_changes_and_removal`、`test_snippet_change_invalidates_previous_code`、`test_historical_folder_pages_updates_and_mixed_locations`、`test_background_worker_loop_resumes_and_keeps_codes_out_of_logs` 原样保留，覆盖新信优先、`code_dirty` 优先、重启续跑、分页、收件人别名、只读与 `has_code`/`code_dirty` 语义；靶向套件日志 `.scratch/e2e_t0288/backend_targeted_final_summary.json` 76 项通过。
- AC-0004：TICK-VALID，re_verified。`test_upgrade_backfills_pending_eligibility_and_downgrade_preserves_data` 在真实 PG 执行降级到 `20270101_0008`、校验邮件/位置/已识别结果保留与旧索引恢复，再升级回 head 断言回填结果（不合格为 false、合格为 true、未检查合格可继续识别）、`verify_baseline_schema(engine) == []` 与 `alembic_version` 为当前 head；`test_migration_validation.py` 单 head 与基线漂移校验通过。
- AC-0005：TICK-VALID，re_verified。同文件第二测试覆盖消息创建、位置增删与换目录、账号换绑、目录角色/状态变化、目录删除与内容失效重检后待办集合与索引一致；既有 `test_delete_account_emits_removal_event`、`test_invalidation_covers_metadata_body_changes_and_removal` 保留并通过（账号删除空账号路径见 minor `t0288_test_f0002`）。

coverage = 5 / 5

verdict: PASS

## Round 2 (2027-01-02T08:34:10+08:00)

reviewed_scope: 9825e3a9c068b207

## Findings

本轮无新增 finding。

## 结论

- 前轮 finding 复核：
    - `t0288_test_f0001`：已消除。`tests/mail_core/test_verification_pending_eligibility.py:117` 的积压样本新增缺失目录 10 条、非有效角色 `sent` 10 条与无位置 10 条，`has_code IS NULL` 总数断言为 331，待办集合、`index_pending` 批次计数与 `EXPLAIN` 索引扫描行仍只覆盖合格待办，零有效位置、缺失目录与非有效角色路径现已直接验证。
    - `t0288_test_f0002`：已消除。`tests/mail_core/test_verification_pending_eligibility.py:295` 在内容失效消息上设置并校验 `is_read`/`is_flagged` 保持不变，`tests/mail_core/test_verification_pending_eligibility.py:345` 断言 `RemoteOperation` 为空，`tests/mail_core/test_verification_pending_eligibility.py:348` 新增带邮件与位置的账号删除级联路径并验证无残留待办；清理与配额不变是触发器不触及这些表的静态不变量，未再单列 finding。
    - `t0288_test_f0003`：已消除。`tests/mail_core/test_verification_pending_eligibility.py:228` 将 `trash_only`、`multi` 与新增 `role_restore` 改为含验证码邮件，补充 `drafts`→`archive`→`junk` 角色恢复路径，`processed == 5` 精确断言，并验证 `trash_only`/`multi`/`role_restore` 处理后分别以 `222222`/`333333`/`444444` 出现在验证码目录；`archive`/`junk` 与位置恢复路径已闭环。
- 改测方向复核：无迁就实现的改测。既有测试改动仍仅有 `tests/mail_core/test_baseline_unit.py:57` 的未来日期常量调整；Round 1 提出的 `processed >= 1` 已收紧为 `== 5`，其余断言均为新增或加强。`tests/mail_core/test_verification_scan_eligibility_concurrency.py:91` 在 `.scratch/e2e_t0288/concurrency_first.log` 中的红灯源于测试夹具在 `flush` 账号前读取 `account.id` 导致 `NotNullViolation`，属测试写错并已修正（先 flush 账号再建目录），最终 `concurrency_second.log` 与 `backend_targeted_final_summary.json`（77 项通过）转绿。
- 本轮新发现：0 条
- 未进表的提示：
    1. 新增并发回归 `tests/mail_core/test_verification_scan_eligibility_concurrency.py:91` 通过 `pg_stat_activity` 确认锁等待后释放阻塞事务，双向覆盖账号停用与目录失效同位置写入的交错，使用真实双会话而非 mock，超时断言在未观测到锁等待时抛错而非放行；含 `# noqa: BLE001` 的线程异常收集辅助会断言 `errors` 为空，不构成静默错误。
    2. `.scratch/e2e_t0288/full_stack_round2.log` 为真实 FastAPI、Worker、PostgreSQL、IMAP 与 Chromium 的 17 项通过记录，含验证码目录桌面/手机打开与刷新恢复遮码，证据文件存在且与改动相关；全栈用例未构造不合格积压样本，该目标由隔离 PostgreSQL 集成与并发测试支撑。
    3. 降级后的目录可读性仍以旧索引定义与邮件/位置/识别结果保留作代理验证，未用旧版查询重放，属可选增强。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_ineligible_backlog_does_not_enter_pending_index_or_scan_plan` 在隔离 PG 构造 300 条停用账号 + 10 条缺失目录 + 10 条 `sent` 非有效角色 + 10 条无位置积压，断言待办集合仅含合格邮件、`index_pending` 批次计数为 1、`EXPLAIN (ANALYZE)` 经 `ix_messages_codes_pending` 扫描行不超过合格规模，且目录只返回合格结果。
- AC-0002：TICK-VALID，re_verified。`test_pending_eligibility_tracks_account_location_folder_and_invalidation_changes` 覆盖账号停用/启用、位置新增/删除/移动、目录 `missing`→`active` 与角色恢复后的待办成员变化，`processed == 5` 后 `eligible`/`checked`/`trash_only`/`multi`/`role_restore` 均以对应候选进入 `code_page`，不合格邮件不在待办或目录中。
- AC-0003：TICK-VALID，re_verified。既有 `test_background_index_priority_eligibility_and_restart_progress`、`test_invalidation_covers_metadata_body_changes_and_removal`、`test_snippet_change_invalidates_previous_code`、`test_historical_folder_pages_updates_and_mixed_locations`、`test_background_worker_loop_resumes_and_keeps_codes_out_of_logs` 原样保留，新测试补充已读/星标保持与 `RemoteOperation` 为空；靶向 PG 套件日志 `.scratch/e2e_t0288/backend_targeted_final_summary.json` 77 项通过。
- AC-0004：TICK-VALID，re_verified。`test_upgrade_backfills_pending_eligibility_and_downgrade_preserves_data` 在真实 PG 执行降级到 `20270101_0008` 校验邮件、位置、`has_code`/`code_dirty` 与旧索引恢复，再升级回 head 校验回填结果、`verify_baseline_schema(engine) == []` 与 `alembic_version`；`test_migration_validation.py` 单 head 与基线漂移校验通过。
- AC-0005：TICK-VALID，re_verified。`test_pending_eligibility_tracks_account_location_folder_and_invalidation_changes` 覆盖消息创建、位置增删改、账号换绑、目录角色/状态变化、目录删除、内容失效与带邮件账号删除级联后的待办一致性，并断言已读/星标不变与无远端操作；新增 `test_scan_eligibility_serializes_concurrent_account_and_folder_changes` 覆盖账号/目录状态变化与位置写入双向并发下的资格一致性。

coverage = 5 / 5

verdict: PASS
