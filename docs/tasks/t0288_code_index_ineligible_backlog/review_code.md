# Task review t0288（reviewer_focus: 代码）

- task：`t0288_code_index_ineligible_backlog`
- spec：`docs/tasks/t0288_code_index_ineligible_backlog/task.md`
- diff_anchor：`5fcede9efb8160ee3d4bcefa06f77aaee6acfc3f`
- target：`git diff 5fcede9efb8160ee3d4bcefa06f77aaee6acfc3f`
- round：1
- reviewed_at：2027-01-02T08:17:32+08:00

reviewed_scope: 26eecd99b5b53fbb

## Findings

### t0288_code_f0001 - 资格触发器在并发状态变化与位置写入下会留下过期 scan_eligible

- 严重度：important
- 锚点：AC-0005（并影响 AC-0001「不合格邮件不进入待办索引、不消耗批次」不变量）
- 位置：`src/mail_core/db/alembic/versions/20270102_0009_verification_scan_eligibility.py:23-53`（`refresh_message_scan_eligible`）、`:57-71`（位置触发器）、`:76-99`（账号触发器）、`:133-153`（消息账号触发器）
- 问题：`scan_eligible` 由触发器按「先读跨表状态算出 eligible、再 UPDATE messages」维护，读写之间没有锁住账号/目录父行。可复现交错：事务 B 执行 `UPDATE accounts SET sync_enabled=false`（账号触发器只更新当时可见的消息，尚未看到 A 的新消息），事务保持未提交；事务 A（Worker 同步插入 Message + MessageLocation）的 FK 检查对账号/目录只取 `FOR KEY SHARE`，与 B 的 `FOR NO KEY UPDATE` 兼容而不等待，其 `refresh_message_scan_eligible` 通过 MVCC 读到账号 `sync_enabled=true` 旧版本并把新消息写成 `scan_eligible=true`。两者依次提交后，停用账号的未检查邮件永久留在 `ix_messages_codes_pending` 中，`has_pending`/`index_pending` 会把它当作合格待办处理，且后续没有账号启停或目录/位置变化就不会被纠正；目录 role/remote_state 并发变化时同理。反向交错下，`refresh_message_scan_eligible` 在等待消息行锁前已算出旧 `eligible`，也可能把刚获得有效位置的合格邮件覆盖为 false，造成合格待办遗漏。
- 建议：重算前先对目标消息行及所属账号/相关目录加锁（如 `SELECT ... FOR UPDATE` / `FOR SHARE`），在拿到锁后的独立语句里重新计算 `scan_eligible`；账号/目录批量触发器同样需要保证不遗漏并发写入的新行。补充两个数据库会话并发交错的回归测试。

## 结论

- 前轮 finding 复核：Round 1，无前轮 finding。
- 本轮新发现：1 条（important 1，minor 0）。
- 未进表的提示：
    - 文件过大：无。`src/mail_core/mail/storage/models.py` 668 行（\<800），`src/mail_core/db/alembic/versions/20270102_0009_verification_scan_eligibility.py` 239 行，`tests/mail_core/test_verification_pending_eligibility.py` 412 行（\<600）；`src/mail_core/db/baseline.py` 481 行但本 task 无净增行数。
    - 圈复杂度：无新增 Python 业务函数；PL/pgSQL 触发器分支简单。
    - 其它观察：资格谓词在查询侧 `verification_codes.py:97-104` 与迁移内 4 处 PL/pgSQL 中重复定义，当前语义一致，后续调整目录角色集合需同步全部位置；`message_location_scan_eligible_changed` 对仅更新 `uid` 的位置行也会触发重算，可用 `UPDATE OF folder_id, message_id` 收窄触发范围，属非阻断优化。
- 总体判断：顺序路径实现完整且测试覆盖充分，但触发器维护在并发账号/目录状态变化与位置写入下会产生过期资格并破坏 AC-0005 一致性，存在 1 条 blocking finding，本轮 FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`verification_codes.py:106-110` 待办谓词改为 `has_code IS NULL AND scan_eligible IS TRUE` 并与 `models.py:295-300`、迁移 `:174-184` 的部分索引一致；`test_ineligible_backlog_does_not_enter_pending_index_or_scan_plan`（`test_verification_pending_eligibility.py:117-189`）构造 300 条停用账号与 1 条仅废纸篓积压，断言索引扫描实际行数 ≤2、只处理 1 条合格待办、目录只返回合格结果，相关目标套件日志记录 76 项通过。
- AC-0002：TICK-VALID，re_verified。迁移 `:57-71`、`:76-99`、`:104-130` 分别覆盖位置增删改、账号重新启用、目录恢复/角色变化后的资格恢复；`test_pending_eligibility_tracks_account_location_folder_and_invalidation_changes`（`test_verification_pending_eligibility.py:206-366`）不改邮件内容即重新进入待办并经 `index_pending` 与 `code_page` 返回验证码。
- AC-0003：TICK-VALID，re_verified。`_pending_query` 的 `code_dirty DESC, sort_time DESC NULLS LAST, id DESC` 排序与 `code_page`、`invalidate_message_code` 触发器保持不变；同一状态测试断言已检查邮件主题变更后 `has_code=None`、`code_dirty=True`、资格恢复后重回待办并输出新码，既有多账号/分页/别名用例仍在目标套件内通过。
- AC-0004：TICK-VALID，re_verified。迁移 `:157-172` 从当前版本回填资格，`:218-239` 降级恢复旧索引并保留列外数据，`baseline.py:17` 与 ORM 元数据 `models.py:295-300,326-329` 同步；`test_upgrade_backfills_pending_eligibility_and_downgrade_preserves_data`（`test_verification_pending_eligibility.py:320-412`）实测降级/升级往返保留邮件、位置、`has_code`/`code_dirty`，并通过 `verify_baseline_schema(engine) == []` 与索引定义断言。
- AC-0005：TICK-VOID，re_verified。顺序写入/删除路径（位置增删改、目录角色/远程状态/删除、账号启停与消息账号变更）均有触发器与测试覆盖，但如 `t0288_code_f0001` 所述，并发账号/目录状态变化与位置写入可留下与可识别范围不一致的 `scan_eligible`，不满足「不出现合格待办遗漏或不合格行滞留」的 AC 语义。

coverage = 5 / 5

verdict: FAIL

## Round 2 (2027-01-02T08:34:22+08:00)

reviewed_scope: 9825e3a9c068b207

## Findings

### t0288_code_f0002 - 消息账号重赋触发器与目录/账号触发器锁顺序反转存在死锁窗口

- 严重度：minor
- 锚点：行为缺陷（并发时序）：`messages.account_id` 重赋与目录角色/远程状态或旧账号启停并发时，PostgreSQL 死锁检测会中止其中一个事务；当前仓库无生产代码路径重赋 `messages.account_id`（仅测试覆盖），故非阻断。
- 位置：`src/mail_core/db/alembic/versions/20270102_0009_verification_scan_eligibility.py:166-201`（`message_account_scan_eligible_trigger`）与 `:124-163`（`folder_scan_eligible_trigger`）、`:96-122`（`account_scan_eligible_trigger`）
- 问题：`BEFORE UPDATE OF account_id ON messages` 先持有消息行锁，再在 `:169-175` 对消息位置所在目录加 `FOR SHARE`，而目录触发器在已持有目录行锁后于 `:140-160` 更新该目录内消息行；旧账号停用触发器在持有账号行锁后更新该账号消息行。可复现交错：事务 A 执行 `UPDATE messages SET account_id=...` 锁住消息 M 后等待目录 F 的 `FOR SHARE`；事务 B 执行 `UPDATE folders SET role='trash' WHERE id=F` 持有 F 行锁、在触发器内更新 M 行时等待 A；双方互等触发死锁（目录变化对旧账号停用的对称场景同理）。
- 建议：统一触发器加锁顺序（例如目录/账号触发器更新消息前先按排序对消息行加锁，或消息账号变更触发器改为先在已锁消息行上计算避免反向等待目录/账号锁），并可用并发会话回归验证。

## 结论

- 前轮 finding 复核：`t0288_code_f0001` 已消除。`20270102_0009_verification_scan_eligibility.py:34-47` 在重算前按序获取消息位置目录 `FOR SHARE`、账号 `FOR SHARE` 与消息行 `FOR UPDATE`，并在拿到锁后的独立语句 `:49-73` 重新计算 `scan_eligible`；`folder_scan_eligible_trigger` `:128-139` 在更新消息前锁定相关账号 `FOR SHARE`，`message_account_scan_eligible_trigger` `:169-181` 锁定目录与新旧账号 `FOR SHARE`。账号停用/启用与目录状态变化同位置写入的两种交错均会串行等待并读取提交后的最新状态，不再产生过期 `scan_eligible`；`tests/mail_core/test_verification_scan_eligibility_concurrency.py:91-231` 用阻塞事务与锁等待断言覆盖账号/目录正反向并发路径，断言非恒真（无锁等待会触发 `_wait_for_backend_lock` 失败）。
- 本轮新发现：1 条（minor 1，important/critical 0）。
- 未进表的提示：
    - 文件过大：无。`models.py` 668 行（\<800），迁移文件 286 行，`test_verification_pending_eligibility.py` 467 行、`test_verification_scan_eligibility_concurrency.py` 231 行（\<600）；`baseline.py` 481 行但本 task 无净增行数。
    - 圈复杂度：无新增 Python 业务函数；PL/pgSQL 触发器分支简单。
    - 其它观察：资格谓词仍在查询侧与迁移 4 处 PL/pgSQL 重复定义，当前一致；`message_location_scan_eligible_changed` 对仅更新 `uid` 的位置行也触发重算，可用 `UPDATE OF folder_id, message_id` 收窄；`refresh_message_scan_eligible` 在消息账号于步骤间被改时按旧 `target_account` 锁定账号，属重赋路径下的极窄窗口，随 f0002 一并梳理锁顺序即可。
- 总体判断：前轮并发一致性 blocker 已真修并有有效并发测试，当前无未解决 critical/important，仅余 1 条无生产调用路径的并发死锁 minor，本轮 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`verification_codes.py:106-110` 待办谓词为 `has_code IS NULL AND scan_eligible IS TRUE`，与 `models.py:295-300`、迁移 `:221-230` 部分索引一致；`test_ineligible_backlog_does_not_enter_pending_index_or_scan_plan`（`test_verification_pending_eligibility.py:124-203`）覆盖停用账号 300 条、缺失目录、非有效角色与无位置积压共 331 条，EXPLAIN 索引扫描行数 ≤2、仅处理 1 条合格待办、目录仅返回合格邮件。
- AC-0002：TICK-VALID，re_verified。迁移 `:77-94`、`:96-122`、`:124-163` 覆盖位置增删改、账号启停、目录恢复及角色/状态变化，并发修复后不再被交错的账号/目录状态覆盖；`test_pending_eligibility_tracks_account_location_folder_and_invalidation_changes`（`test_verification_pending_eligibility.py:206-366`）覆盖 drafts→archive→junk 角色恢复、账号重启用、缺失目录恢复后自动重新识别并出现在目录。
- AC-0003：TICK-VALID，re_verified。`_pending_query` 的 `code_dirty DESC, sort_time DESC NULLS LAST, id DESC` 排序与 `invalidate_message_code` 触发器未变；同一状态测试断言已检查邮件主题变更后 `has_code=None`、`code_dirty=True`、资格恢复后重回待办并输出新码，同时断言 `is_read`/`is_flagged` 未被资格维护修改且无 `RemoteOperation` 生成。
- AC-0004：TICK-VALID，re_verified。迁移 `:204-219` 回填既有资格，`:267-286` 降级恢复旧索引并保留列外数据，`baseline.py:17` 与 ORM 元数据 `models.py:295-300,326-329` 同步；`test_upgrade_backfills_pending_eligibility_and_downgrade_preserves_data`（`test_verification_pending_eligibility.py:368-467`）实测降级/升级往返保留邮件、位置与 `has_code`/`code_dirty`，并断言 `verify_baseline_schema(engine) == []` 与索引定义。
- AC-0005：TICK-VALID，re_verified。顺序写入/删除与账号级联删除路径由触发器及 `test_verification_pending_eligibility.py:206-366` 覆盖；并发账号/目录状态变化与位置写入经 `test_verification_scan_eligibility_concurrency.py:91-231` 两种交错验证最终 `scan_eligible` 与可识别范围一致，前轮过期资格缺陷已消除。

coverage = 5 / 5

verdict: PASS
