# Task review t0290（reviewer_focus: 代码）

- task：`t0290_message_account_eligibility_lock_order`
- spec：`docs/tasks/t0290_message_account_eligibility_lock_order/task.md`
- diff_anchor：`cf278952f1f6ce460e2c7d5c763806f0dbb94cf9`
- target：`git diff cf278952f1f6ce460e2c7d5c763806f0dbb94cf9`
- round：1
- reviewed_at：2027-01-02T16:08:27+08:00

reviewed_scope: 75b8f6565100f7dc

## Findings

### t0290_code_f0001 - 账号/目录更新仍与位置写入及重算函数互持行锁形成死锁

- 严重度：critical
- 锚点：AC-0001（触发器与重算函数采用统一锁顺序）；行为缺陷：账号或目录更新与既有消息的位置写入/资格重算并发时必现死锁，事务被 PostgreSQL 中止
- 位置：`src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:66-89`（`account_scan_eligible_before_trigger`）、`:136-152`（`folder_scan_eligible_before_trigger`）、`:278-326`（`message_location_scan_eligible_lock_trigger`）、`:10-44`（`refresh_message_scan_eligible`）
- 问题：迁移声称统一为「消息行优先、再账号与目录行」，但父表 BEFORE 触发器在 `UPDATE accounts` / `UPDATE folders` 已经持有账号行/目录行锁之后执行，随后才执行 `SELECT ... FROM messages ... FOR UPDATE`（`:72-76`、`:143-150`），实际顺序是父行→消息行；而位置写入触发器与重算函数反过来先锁消息行，再 `FOR SHARE` 等待账号行/目录行（`:315-323`、`:17-38`）。两种相反顺序可直接成环：
    - `T1` 执行 `UPDATE accounts SET sync_enabled = false WHERE id = A`：语句锁住账号 A 行，BEFORE 触发器在 `SELECT ... FROM messages WHERE account_id = NEW.id FOR UPDATE` 等待消息 M1。
    - `T2` 对已存在消息 M1（归属 A）执行 `INSERT`/`UPDATE`/`DELETE message_locations`：触发器先锁 M1，再 `SELECT ... FROM accounts ... FOR SHARE` 等待账号 A 行。
    - 两事务互等，PostgreSQL 死锁检测中止其中一个。目录路径同理：`UPDATE folders SET role/remote_state/account_id` 持有目录行锁后在 `:143-150` 等待消息 M1，而位置写入触发器/重算函数持有 M1 后在 `:291`、`:312`、`:323` 等待目录行 `FOR SHARE`。直接调用 `SELECT refresh_message_scan_eligible(M1)` 与账号启停并发也可形成同一环（`:17-28` 先锁消息再 `FOR SHARE` 账号）。
    - 独立复验：在一次性隔离 schema 中仅装载本迁移的 `ACCOUNT_BEFORE_0010` 与 `LOCATION_LOCK_0010` 函数及对应触发器，按上述交错执行（先用辅助事务锁住同账号另一条消息，使账号更新事务持账号锁等待消息，再让位置写入事务持消息等待账号锁），双会话复现 `DeadlockDetected: deadlock detected`。
    - 既有并发用例未暴露该环：`test_verification_scan_eligibility_concurrency.py` 的 `concurrent-disable-reverse` / `concurrent-folder-reverse` 在写入事务中新建未提交消息，账号/目录触发器的语句快照看不到该消息，不会在消息行上等待；本次新增用例只覆盖消息换绑与账号/目录/重算的竞争，未覆盖既有消息的位置 `INSERT/UPDATE/DELETE` 与账号/目录更新竞争，也未覆盖 `refresh` 与账号启停竞争。生产路径 `src/mail_core/sync/metadata.py:165,175`、`src/mail_core/sync/remote_push_move.py:124` 会对既有消息增删位置，用户启停账号（`UPDATE accounts.sync_enabled`）与同步任务（目录角色/状态更新、位置增删）可并发，属真实可达场景。
- 建议：重新确定全局统一锁顺序并让所有入口一致：若接受父表 `UPDATE` 天然先锁父行，则位置锁触发器、`refresh_message_scan_eligible` 等路径必须先锁账号/目录再锁消息（或证明与父触发器集合并集有序且无环）；若保留消息优先，则父表触发器不能先持父行锁再锁消息。补齐回归：既有消息位置写入与账号启停/目录变更双顺序、`refresh_message_scan_eligible` 与账号启停双顺序，断言无 `DeadlockDetected` 且终态资格与谓词一致。同时修正文件首行「message-before-parent order」与实现不符的描述。

### t0290_code_f0002 - 资格谓词 SQL 多处重复且 AFTER 触发器重复执行同一资格扫描

- 严重度：minor
- 锚点：代码质量 / DRY / 性能
- 位置：`src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:32-42`、`:78-118`、`:155-226`、`:259-269`、`:92-131`、`:229-274`、`:531-559`
- 问题：同一资格谓词在 7 处逐字重复；其中 `account_scan_eligible_before_trigger`（`:78-118`）与 `folder_scan_eligible_before_trigger`（`:155-226`）在同一条 `UPDATE` 的 `SET` 与 `WHERE` 中各重复一次，单条语句对每行做两遍相关子查询；`account_scan_eligible_trigger`（`:92-131`）与 `folder_scan_eligible_trigger`（`:229-274`）在 BEFORE 触发器已写入正确值后仍再扫描同一批消息并按行调用 `refresh_message_scan_eligible`，属冗余的第二遍扫描；谓词未来变更需同步 7 处，易出现修复遗漏。
- 建议：把资格谓词收敛为单一 SQL 函数/表达式供各触发器与迁移回填调用；若保留 AFTER 触发器兜底，限定为仅处理 BEFORE 后仍不一致的行并避免逐行重算，或移除与 BEFORE 重复的扫描。

## 结论

- 前轮 finding 复核：本轮为首轮，无前轮 finding。
- 本轮新发现：2 条（1 critical、1 minor）。
- 未进表的提示：`src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py` 574 行（≥400 实现源码阈值，PL/pgSQL 字符串占主要篇幅），未进 finding 表；测试文件 508/548 行低于 600 阈值；未见圈复杂度 ≥15 函数。
- 总体判断：账号/目录更新与既有消息位置写入/资格重算仍会死锁，AC-0001「统一锁顺序」未成立，存在未解决 critical，FAIL。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。迁移往返与旧行修复已实现（降级恢复的 0009 函数体与原文一致、升级回填谓词正确），但独立复验迁移触发器锁序发现账号/目录更新与位置写入/重算并发死锁，统一锁顺序未成立。
- AC-0002：TICK-VALID，re_verified。消息换绑触发器只锁新账号行并基于 `NEW.account_id` 计算，目录触发器持有目录行后按消息 id 排序加锁并重算，两种顺序终态由目录触发器/换绑触发器串行化；新增用例覆盖目录角色/状态/归属场景并通过。
- AC-0003：TICK-VALID，re_verified。换绑与旧/新账号启停两种顺序下，旧账号触发器按 `m.account_id = NEW.id` 重算停用/启用，换绑后新账号行 `FOR SHARE` 等待提交后读取最新 `sync_enabled`，新增用例双顺序通过。
- AC-0004：TICK-VALID，re_verified。`refresh_message_scan_eligible` 首条语句即对消息行 `FOR UPDATE` 并读取 `account_id` 至 `target_account`，后续谓词与更新使用同一 `target_account`；重算期间换绑被消息行锁串行化，终态严格按最新 `account_id` 计算。
- AC-0005：TICK-VALID，re_verified。迁移与触发器仅更新 `scan_eligible`（修复回填与各触发器 SET 均只改该列），不触碰 `is_read`/`is_flagged`/正文/验证码标记，也不产生远端操作；既有 `test_verification_pending_eligibility.py` 与并发用例保留并通过（实施日志 43 passed / 23 passed）。

coverage = 5 / 5

verdict: FAIL

## Round 2 (2027-01-02T16:23:38+08:00)

reviewed_scope: b1b710bf09137d54

### 前轮 finding 复核

- `t0290_code_f0001`：原报具体成环已消除（账号/目录更新改为 AFTER 触发器按消息 id 升序锁消息；位置写入触发器改为目录按 id 排序 → 账号 → 消息；`refresh_message_scan_eligible` 改为先目录后消息）。独立隔离复验原「账号更新 vs 既有消息位置写入」及「目录更新 vs 位置写入」路径不再死锁。但同一统一锁序目标仍未成立，残留可复现死锁见本轮 `t0290_code_f0003`。
- `t0290_code_f0002`：已消除。资格谓词收敛为单一 SQL 函数 `verification_scan_eligible`（`src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:10-31`），BEFORE 重复扫描已移除，父表触发器单次加锁后由 computed CTE 比较更新；降级恢复的 0009 函数文本属回退必需，不构成重复逻辑。

### t0290_code_f0003 - 位置写入触发器的 AFTER 重算在持消息锁时补锁新目录行仍会与目录更新死锁

- 严重度：critical
- 锚点：AC-0001（触发器与重算函数采用统一锁顺序）；行为缺陷：同一条消息并发新增位置后，另一事务删除其旧位置并与目录更新交错时，PostgreSQL 报 `DeadlockDetected` 并中止事务
- 位置：`src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:33-63`（`refresh_message_scan_eligible` 先在 `:40-48` 锁目录、`:50-53` 锁消息，随后被 0009 AFTER 位置触发器在已持消息锁时调用）、`:155-241`（`message_location_scan_eligible_lock_trigger` 在 BEFORE 仅按当时快照锁目录）；关联 0009 位置 AFTER 触发器 `src/mail_core/db/alembic/versions/20270102_0009_verification_scan_eligibility.py:77-94`、目录 AFTER 触发器 `:66-134`
- 问题：位置写入 BEFORE 触发器锁的目录集合来自其语句快照；它随后等待并取得消息行锁。若另一事务在此期间提交了该消息的新位置，AFTER 触发器调用 `refresh_message_scan_eligible` 会重新读取当前位置并在**已持有消息锁**时对新增目录执行 `FOR SHARE`（`:40-48`），形成消息行→目录行的反向等待；目录更新事务本身先持有目录行（`UPDATE folders` 语句行锁），其 AFTER 触发器再按目录→账号→消息顺序等待消息行（`:106-115`），两者成环。
    - 可复现场景（自增目录 id 无影响）：初始消息 M 仅位于目录 F1。
        1. `T2` 在事务内向 M 插入新位置 `(M, F2)`（目录 F2 独立存在），暂不提交；
        2. `T1` 删除位置 `(M, F1)`：其 BEFORE 触发器的快照看不到未提交的 F2，仅锁 F1 `FOR SHARE` 与账号，随后在锁消息 M 时等待 `T2`；
        3. `T2` 提交释放 M，`T1` 取得 M 行锁；
        4. `T3` 更新目录 F2（`role`/`remote_state`/`account_id`），持有 F2 行锁，AFTER 触发器锁定 F2 中消息时等待 M；
        5. `T1` 删除 F1 后进入 AFTER 触发器调用 `refresh_message_scan_eligible(M)`，该函数尝试对当前位置目录 F2 执行 `FOR SHARE`，等待 `T3` 持有的 F2 行锁；`T3` 等待 `T1` 持有的 M 行锁 → 死锁，一方被 PostgreSQL 中止。
    - 独立复验：在一次性隔离 schema 装载迁移 0010 的实际函数/触发器及 0009 位置 AFTER 触发器，上述三事务交错（仅加临时暂停触发器确定化时序，不改变任何锁语句）稳定复现 `DeadlockDetected`（`T3` 目录更新事务被中止）。
    - 新并发用例未覆盖：`test_location_writes_and_refresh_serialize_with_parent_updates` 每次仅单写者操作目标消息，没有另一位置写者在 BEFORE 取快照后扩大该消息目录集合。
- 建议：`refresh_message_scan_eligible` 不应在调用方已持消息锁时补锁新目录行。仅依赖消息行锁即可串行化全部资格写入（目录/账号更新触发器的 AFTER 重算同样先持消息锁，目录行更新本身已提交）；可移除 `refresh_message_scan_eligible` 内的目录预锁（或在 AFTER 路径使用不再取目录锁的重算入口），并确认独立调用与各 AFTER 路径的最终一致性后补充上述三事务回归。

### t0290_code_f0004 - 跨账号双向并发换绑叠加两账号启停可形成多事务等待环

- 严重度：minor
- 锚点：潜在并发时序缺陷（当前无生产换绑路径，未影响既有 AC 成对场景）
- 位置：`src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:66-88`（`account_scan_eligible_trigger` 持账号行后锁该账号消息）、`:136-153`（`message_account_scan_eligible_trigger` 持消息行后锁目标账号 `FOR SHARE`）
- 问题：消息换绑触发器天然先持消息行再取目标账号 `FOR SHARE`，账号启停触发器先持账号行再锁该账号消息。单次换绑与单一账号启停成对无环（目标账号≠原账号，账号触发器快照不含换绑中消息）；但两账号双向同时换绑并叠加各自启停时可成环：初始 M1 属 A、M2 属 B；并发事务 `U_A` 启停 A（持 A，等待快照内 M1）、`U_B` 启停 B（持 B，等待 M2）、`R1` 将 M1 从 A 换绑到 B（持 M1，等待 B `FOR SHARE`）、`R2` 将 M2 从 B 换绑到 A（持 M2，等待 A `FOR SHARE`）→ `U_A→M1→B→M2→A` 闭环。当前生产无换绑调用，属低概率潜在缺陷。
- 建议：若后续启用换绑业务路径，需为该多路环提供串行化（如换绑事务统一先取旧/新账号固定顺序锁或限制并发换绑）；当前至少记录为已知限制并保留成对用例。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。迁移升级/降级往返与残留资格修复真实实现且降级恢复 0009 函数一致，但触发器与重算函数仍未达成统一锁顺序：`refresh_message_scan_eligible` 在 AFTER 路径持消息锁后补锁新目录行，与目录更新成环，独立复现 `DeadlockDetected`。
- AC-0002：TICK-VALID，re_verified。消息换绑触发器按最新目标账号重算，目录 AFTER 触发器按目录→账号→消息顺序加锁并基于当前目录状态重算；真实锁阻塞交错的目录角色/状态/归属双顺序用例覆盖并通过。
- AC-0003：TICK-VALID，re_verified。旧/新账号启停与消息换绑双顺序下，账号 AFTER 触发器按消息 id 升序锁定并重算，换绑在消息行锁上取目标账号共享锁并读取最新 `sync_enabled`，不出现停用账号残留或启用遗漏。
- AC-0004：TICK-VALID，re_verified。`refresh_message_scan_eligible` 取得消息行锁后读取 `account_id` 并以该账号计算谓词，换绑与重算在消息行锁上串行，最终资格按最新归属计算。
- AC-0005：TICK-VALID，re_verified。迁移与触发器仅更新 `scan_eligible`，不触碰已读/标星、正文、验证码标记及远端状态；既有资格顺序用例与并发用例保留，实施日志 44 passed / 23 passed 证据齐备。

coverage = 5 / 5

verdict: FAIL

## Round 3 (2027-01-02T16:28:40+08:00)

reviewed_scope: f718d9296c13bb63

### 前轮 finding 复核

- `t0290_code_f0003`：已消除。`refresh_message_scan_eligible` 已移除目录行预锁（`src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py:33-59`），仅先对消息行 `FOR UPDATE` 后读取账号归属并计算谓词，不再在调用方已持消息锁时补锁目录行。独立隔离 schema 装载当前迁移函数与触发器重放 Round 2 三事务场景（位置写入提交新目录 → 删除旧位置持消息锁 → 目录更新等待消息锁）：三事务全部提交且无 `DeadlockDetected`，终态 `scan_eligible=false` 与谓词一致。新增 `test_refresh_while_message_is_locked_does_not_acquire_folder_lock` 覆盖持消息锁调用重算与目录更新并发，目录更新 AFTER 触发器等待消息锁后按新目录状态重算收敛。最终一致性仍由目录/账号 AFTER 触发器在消息行锁上重算保证：目录行更新未提交时重算读到旧值，目录触发器提交前会等待消息锁并在取得后按新状态覆盖；位置写入与目录更新在目录行 `SHARE`/排他锁上串行，无残留成环。
- `t0290_code_f0004`：按遗留处置，已核实 `docs/tasks/t0297_multi_account_rebind_concurrency/task.md` 与 `progress.md` 建立草稿跟踪，`docs/tasks/t0290_message_account_eligibility_lock_order/progress.md` Round 2 处置表记录 `遗留` 指向 `t0297`。多消息跨账号双向换绑叠加双账号启停的多事务等待环仍为已知限制，但当前生产无消息换绑调用，不影响本 task AC 成对场景，不构成未解决 blocking；后续由 t0297 处理。

### 本轮新发现

无。已复核移除目录预锁后的锁依赖（重算仅取消息行锁、无后续等待，无法参与环；目录/账号触发器先持父行后取消息锁并按最新状态重算）、迁移降级恢复 0009 函数一致性、升级回填与资格谓词语义、`scan_eligible` 单列写入边界及安全/契约/性能相关路径，未发现新缺陷。

- 未进表的提示：`src/mail_core/db/alembic/versions/20270102_0010_verification_eligibility_lock_order.py` 431 行（≥400 实现源码阈值，PL/pgSQL 字符串占主要篇幅），不阻断；测试文件均低于 600 行；未见圈复杂度 ≥15 函数。
- 系统性 follow-up：`t0297`（多消息跨账号双向换绑与账号启停并发，已建草稿跟踪）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。迁移升级修复残留资格、降级恢复 0009 函数与谓词原文一致，触发器与重算函数按父行→消息行或仅消息行加锁，独立复验原三事务场景无死锁且终态资格一致。
- AC-0002：TICK-VALID，re_verified。消息换绑与目录角色/状态/归属双顺序用例通过真实锁阻塞交错验证，目录 AFTER 触发器按目录→账号→消息顺序加锁并基于当前目录状态重算。
- AC-0003：TICK-VALID，re_verified。旧/新账号启停与消息换绑双顺序下，账号 AFTER 触发器按消息 id 升序锁定并重算，换绑在消息行锁上取目标账号共享锁读取最新 `sync_enabled`，不出现停用账号残留或启用遗漏。
- AC-0004：TICK-VALID，re_verified。`refresh_message_scan_eligible` 取得消息行锁后读取 `account_id` 并以该账号计算谓词，与换绑在消息行锁上串行，最终资格严格按最新归属计算。
- AC-0005：TICK-VALID，re_verified。迁移与触发器仅更新 `scan_eligible`，不触碰已读/标星、正文、验证码标记及远端状态；既有顺序路径与并发用例保留，实施日志 45 passed / 23 passed。

coverage = 5 / 5

verdict: PASS
