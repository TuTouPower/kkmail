# Task review t0290（reviewer_focus: 测试）

- task：`t0290_message_account_eligibility_lock_order`
- spec：`docs/tasks/t0290_message_account_eligibility_lock_order/task.md`
- diff_anchor：`cf278952f1f6ce460e2c7d5c763806f0dbb94cf9`
- target：`git diff cf278952f1f6ce460e2c7d5c763806f0dbb94cf9`
- round：1
- reviewed_at：2027-01-02T16:20:00+08:00

reviewed_scope: 75b8f6565100f7dc

## Findings

### t0290_test_f0001 - 并发用例串行执行，无法触发也不验证死锁

- 严重度：critical
- 锚点：AC-0002、AC-0003、AC-0004（并发交错与无死锁断言无有效验证）
- 位置：`tests/mail_core/test_verification_scan_eligibility_concurrency.py:246-278`（`_run_overlapping`，被 `372-508` 四个新用例调用）
- 问题：`_run_overlapping` 先等待 `first_action(db)` 完整返回后才设置 `first_started`，随后 `release` 前只做 Python 事件等待，不再获取任何数据库锁；第二事务在 `first_action` 完成全部加锁之后才启动。两个事务因此不可能出现互相等待对方已持有锁的环路，所谓「两种顺序交错不发生死锁」在构造上恒真；即使回退到 `20270102_0009` 的反向加锁顺序，死锁环路也无法在该调度下出现。第二线程仅在 `second_action` 前设置 `second_started`，未确认其已进入语句或阻塞在 `Lock` 等待（与文件内既有 `_wait_for_backend_lock` 的锁等待观察不同），仅靠 `time.sleep(0.1)` 后 `release`，时序稍慢时第二事务甚至可能在第一事务提交后才真正执行；`test_message_rebind_after_message_row_lock_does_not_deadlock` 同样在首事务完全结束操作后才启动竞争事务，名称声称的死锁验证不成立。故 AC-0002/0003 的「双方事务均在有限时间内完成且不发生死锁」与 AC-0004 的「重算过程中被并发重赋」均缺少可信证据，用例只验证了单侧持锁后的串行收敛。
- 建议：改为真正交错的锁获取：两侧事务各自先持有对方所需的锁，再请求第二把锁，并通过 `pg_stat_activity.wait_event_type = 'Lock'`（复用 `_wait_for_backend_lock`）确认阻塞已发生后再放行；断言观察到锁等待且双方在限时内完成。提交前应在 `20270102_0009` 旧实现上确认该用例红灯，再切到 `20270102_0010` 转绿。

### t0290_test_f0002 - 「目录归属变更」用例的 account_id 更新为无操作，未覆盖归属并发分支

- 严重度：important
- 锚点：AC-0002（消息账号重赋与目录归属变更并发）
- 位置：`tests/mail_core/test_verification_scan_eligibility_concurrency.py:378-384`（`test_message_rebind_and_folder_changes_both_orders_converge` 的 `owner-move-folder-first` / `owner-move-message-first`）
- 问题：两个 `owner-move` 用例通过 `folder_values = {"account_id": "b"}` 转成 `ids["account_b"]` 更新目标目录归属，但 `_rebind_setup` 默认 `target_owner="b"`（`281-292`、`310-317`），目标目录初始已属于 `account_b`，实际执行的是把 `account_id` 写成原值的无变化 UPDATE。触发器 `folder_scan_eligible_before` 的 `WHEN (OLD.account_id IS DISTINCT FROM NEW.account_id OR ...)` 为假不会执行，目录归属变更触发器分支完全未被触达；用例期望值 `True` 仅由消息换绑到 `account_b` 得到，去掉目录更新也照样通过。全套测试亦无其他修改 `Folder.account_id` 的用例，AC-0002 明确要求的目录归属并发变更无真实测试。
- 建议：让 `owner-move` setup 的目标目录初始归属与目标值不同（例如先归 `account_a` 再改为 `account_b`，或反之并同步期望值），并断言更新确实改变列值且两种顺序都经过归属变更分支。

### t0290_test_f0003 - 重算并发用例的命名与实际执行顺序相反

- 严重度：minor
- 锚点：行为缺陷（测试可读性与场景审计误导）
- 位置：`tests/mail_core/test_verification_scan_eligibility_concurrency.py:437-441`、`462-469`（`test_refresh_during_rebind_uses_latest_account_and_converges`）
- 问题：`refresh_first=True` 的分支调用 `_run_overlapping(refresh_action, change_action)`，即重算先执行，但用例名 `rebind-first`（`first_kind="rebind"`）与 `location-first` 对应的实际顺序相反；按名审计会误判「重赋先执行」场景已被覆盖。另 `test_message_rebind_after_message_row_lock_does_not_deadlock` 中 `Session = get_session_factory()` 未使用。
- 建议：将布尔量/用例名改为直接表达先执行动作（如 `refresh_first` / `rebind_first`）并删除未使用变量。

## 结论

- 前轮 finding 复核：首轮，无前轮 finding。
- 改测方向复核：仅将既有 `test_upgrade_backfills_pending_eligibility_and_downgrade_preserves_data` 的 `CURRENT_HEAD_REVISION` 期望由 `20270102_0009` 更新为 `20270102_0010`，属于随新增迁移同步当前 head 常量；未把既有断言改为迁就实现，旧并发与顺序用例保持原样。
- 本轮新发现：3 条（critical 1、important 1、minor 1）
- 未进表的提示：`.scratch/e2e_t0290/concurrency_dual_session_verification.log` 存在，记录真实 PostgreSQL 迁移到 `20270102_0010` 后 5 个并发用例通过输出，属于真实数据库双会话证据而非 mock/jsdom，与修改目标相关；但该证据同样受 f0001 的串行调度限制。`.scratch/t0290_targeted.log` 中另有一次失败并中断的早期运行，最终交付引用的 `t0290_verification.log` 与 `t0290_schema.log` 为通过记录。
- 总体判断：核心并发 AC 的测试无法验证死锁消除且目录归属并发用例为无操作，存在未解决 critical/important。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/mail_core/test_verification_pending_eligibility.py:470-548` 翻转 stale `scan_eligible` 后经降级/升级修复并断言资格、位置、验证码标记与 schema；既有 `368-467` 往返用例同步 head 0010 后验证索引定义与数据保留。
- AC-0002：TICK-VOID，re_verified。并发 helper 先完成首事务全部加锁再启动第二事务，无法产生死锁环路（f0001）；目录归属并发用例的 `account_id` 更新为无操作（f0002），归属变更分支无有效测试。
- AC-0003：TICK-VOID，re_verified。账号启停双向 case 的最终 `scan_eligible` 断言真实，但同样使用串行 `_run_overlapping`，无法验证并发交错下的无死锁与锁等待（f0001）。
- AC-0004：TICK-VOID，re_verified。`test_refresh_during_rebind_uses_latest_account_and_converges` 仅断言最终状态，且一侧顺序中重算在重赋启动前已执行完毕，未真正覆盖重算过程中并发重赋与旧账号判定窗口（f0001）。
- AC-0005：TICK-VALID，re_verified。既有 `test_pending_eligibility_tracks_account_location_folder_and_invalidation_changes` 与 `test_scan_eligibility_serializes_concurrent_account_and_folder_changes` 保留，`t0290_verification.log`/`t0290_concurrency.log` 显示通过，断言覆盖 is_read/is_flagged、验证码结果与 `RemoteOperation` 不变。

coverage = 5 / 5

verdict: FAIL

## Round 2 (2027-01-02T16:30:00+08:00)

reviewed_scope: b1b710bf09137d54

### 前轮 finding 复核

- `t0290_test_f0001`：已消除。新增辅助 `run_prelocked_rebind_pair` 先由首事务以 `SELECT ... FOR UPDATE` 持有消息行，竞争事务实际执行并阻塞后再放行换绑；`run_held_statement_then_second` 在首事务持有锁后等待第二事务，并由 `wait_for_backend_lock` 通过 `pg_stat_activity.wait_event_type = 'Lock'` 观测确认阻塞后才释放，不再依赖固定 sleep。`test_message_rebind_and_folder_changes_both_orders_converge`（`tests/mail_core/test_verification_message_account_concurrency.py:31-177`）的 rebind-first 用例可对 `20270102_0009` 反向锁顺序形成真实环路，folder-first 用例观测竞争事务阻塞；账号启停双顺序（`180-222`）与重算并发（`225-260`）同样经锁等待确认，最终资格断言保留。前轮「首事务完成全部操作后竞争事务才启动且无锁等待观测」的结构性问题已不存在。
- `t0290_test_f0002`：已消除。目录归属用例改为 `owner-a-to-b-*` 与 `owner-b-to-a-*`（`tests/mail_core/test_verification_message_account_concurrency.py:99-150`），setup 初始归属与更新目标相反（`target_owner` / `target_account` 分属 a、b），`folder_values["account_id"]` 真实改写目录归属并触达目录归属触发器分支，同时断言字面期望值与 `_expected_eligible` 谓词结果。
- `t0290_test_f0003`：已消除。用例名称与执行顺序一致（`rebind-first-*` / `folder-first` / `account-first` / `refresh-first-*`），未使用变量已移除，用例拆分到独立测试文件并通过共享 support 模块复用真实 PostgreSQL 辅助。
- `t0290_test_f0004`（本轮新增）：见下。

### Findings

### t0290_test_f0004 - 账号与目录更新「无死锁」用例仍为串行持锁，未验证标题声称的消息排序

- 严重度：minor
- 锚点：行为缺陷（测试可信：名称与 docstring 声称验证消息按 id 升序加锁且无死锁，实际只能验证串行最终态）
- 位置：`tests/mail_core/test_verification_message_account_concurrency.py:263-297`（`test_account_and_folder_updates_use_message_order_without_deadlock`）
- 问题：该用例使用 `run_held_statement_then_second(account_update, folder_update)`，首事务（账号停用）完整执行完毕并持有全部消息行锁后，第二事务（目录改废纸篓）才启动并阻塞等待；首事务在等待期间不再申请新的数据库锁，双方不可能形成互持锁环路。若实现移除账号/目录触发器中的 `ORDER BY m.id FOR UPDATE` 或颠倒消息加锁顺序，本用例仍会通过，不能验证函数名与文档字符串宣称的升序加锁与死锁消除；它实际只覆盖了串行执行后的终态资格。
- 建议：若要保留死锁语义验证，构造两事务分别先持不同消息/父行锁再交叉请求的真实环路（可复用预锁消息行模式），或去掉 `without_deadlock`/升序加锁的表述，仅保留为串行终态回归。

### 结论

- 前轮 finding 复核：`t0290_test_f0001` 已消除；`t0290_test_f0002` 已消除；`t0290_test_f0003` 已消除。
- 改测方向复核：本轮既有测试仅同步新增迁移 head 常量与抽取共享辅助，原断言与四段并发场景完整保留；新增与重写用例均以显式期望值加独立谓词 SQL 双重断言，无迁就实现的改测。
- 本轮新发现：1 条（minor）
- 未进表的提示：`.scratch/e2e_t0290/` 下三份日志齐全且与修改目标对应：`concurrency_dual_session_verification.log` 记录真实 PostgreSQL 迁移到 `20270102_0010` 后 6 个并发用例通过，`verification_suite.log` 44 个验证码相关用例通过，`migration_schema_suite.log` 23 个迁移与 schema 用例通过；`.scratch/t0290_verification.log` 与 `.scratch/t0290_schema.log` 与上述计数一致。危险模式扫描未发现恒真断言、删改断言、skip/only、mock 或阈值掩盖。
- 总体判断：前轮 critical/important 已消除，当前仅有 1 条非阻断 minor，AC 全部具备可信测试支撑。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_eligibility_lock_order_migration_roundtrip_repairs_stale_rows`（`tests/mail_core/test_verification_pending_eligibility.py:470-548`）与既有升级/降级往返用例验证旧行修复、数据/索引保留及 schema 校验；`test_location_writes_and_refresh_serialize_with_parent_updates`（`tests/mail_core/test_verification_scan_eligibility_concurrency.py:232-466`）与换绑并发用例经真实锁等待验证统一锁序无死锁。
- AC-0002：TICK-VALID，re_verified。`test_message_rebind_and_folder_changes_both_orders_converge` 覆盖角色启停、状态显隐、归属 a↔b 双向共 12 个双顺序用例，rebind-first 经预锁消息行与 `wait_for_backend_lock` 构造真实竞争，终态同时断言字面期望与 `_expected_eligible`。
- AC-0003：TICK-VALID，re_verified。`test_message_rebind_and_account_toggles_both_orders_converge` 覆盖旧/新账号启停与消息重赋双顺序 8 个用例，均确认竞争事务真实阻塞后推进，终态覆盖停用账号不滞留与启用账号不遗漏。
- AC-0004：TICK-VALID，re_verified。`test_refresh_during_rebind_uses_latest_account_and_converges` 双顺序覆盖重算与换绑竞争（含新账号停用与新账号启用但目录废纸篓），rebind-first 下重算阻塞于消息行锁后按最新账号重算，若按旧账号写出会被终态断言捕获。
- AC-0005：TICK-VALID，re_verified。既有 `test_pending_eligibility_tracks_account_location_folder_and_invalidation_changes`、`test_scan_eligibility_serializes_concurrent_account_and_folder_changes` 与原有断言保留，`.scratch/e2e_t0290/verification_suite.log` 44 passed 及并发日志 6 passed 支持顺序路径、位置增删改及只更新 `scan_eligible` 的既有覆盖。

coverage = 5 / 5

verdict: PASS

## Round 3 (2027-01-02T16:45:00+08:00)

reviewed_scope: f718d9296c13bb63

### 前轮 finding 复核

- `t0290_test_f0004`：已消除。用例已改名为 `test_concurrent_account_and_folder_updates_serialize_and_converge`（`tests/mail_core/test_verification_message_account_concurrency.py:263-297`），docstring 改为「目录更新等待未提交账号更新持有的账号锁」，与 `run_held_statement_then_second` 的实际行为一致；不再声称验证消息升序加锁或无死锁，同时仍由 `wait_for_backend_lock` 观测竞争事务阻塞并断言终态资格。Round 2 的 `t0290_test_f0001` / `t0290_test_f0002` / `t0290_test_f0003` 修复无回退。
- Round 2 新问题扫描：`test_location_writes_and_refresh_serialize_with_parent_updates` 的 `expect_writer_block` 由仅账号父更新特例改为所有 `refresh` 写者均为 `False`（`tests/mail_core/test_verification_scan_eligibility_concurrency.py:375-453`），对应本迁移 `refresh_message_scan_eligible` 仅锁消息行、不再预锁目录行的设计；若重算重新获取目录锁，目录父更新持锁时重算会阻塞并使该断言失败，属有效行为反向断言而非弱化。新增 `test_refresh_while_message_is_locked_does_not_acquire_folder_lock`（`527` 行附近，`tests/mail_core/test_verification_scan_eligibility_concurrency.py:454-527`）以真实消息行锁与目录更新阻塞交错验证持消息锁重算不再等待目录行锁，终态断言 `False` 且与 `_expected_eligible` 一致，覆盖 Round 2 代码 finding 的根因。

### Findings

本轮零 finding。

### 结论

- 前轮 finding 复核：`t0290_test_f0004` 已消除。
- 改测方向复核：`expect_writer_block` 对 `refresh` 的期望调整与「重算只锁消息行」的目标行为一致且可反向捕获回归，未迁就实现；既有断言保持。
- 本轮新发现：0 条
- 未进表的提示：`.scratch/e2e_t0290/` 三份日志为当前版本输出：`concurrency_dual_session_verification.log` 7 passed、`verification_suite.log` 45 passed、`migration_schema_suite.log` 23 passed，与 `progress.md` 收尾报告一致；危险模式扫描未发现恒真断言、删改断言、skip/only、mock 或阈值掩盖。
- 总体判断：前轮 minor 已修正，新增重算锁回归可信，当前无未解决 critical / important。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。迁移升级/降级往返与 stale 行修复测试保留（`tests/mail_core/test_verification_pending_eligibility.py:470-548`），新增持消息锁重算与目录更新并发回归验证重算不再反向锁目录行，并发与 schema 日志 7/45/23 passed。
- AC-0002：TICK-VALID，re_verified。`test_message_rebind_and_folder_changes_both_orders_converge` 的角色/状态/归属双向 12 个双顺序用例保留，采购预锁消息行与后端锁等待观测，终态字面期望与 `_expected_eligible` 双重断言。
- AC-0003：TICK-VALID，re_verified。`test_message_rebind_and_account_toggles_both_orders_converge` 的旧/新账号启停双顺序 8 个用例保留并通过，覆盖停用不滞留与启用不遗漏。
- AC-0004：TICK-VALID，re_verified。`test_refresh_during_rebind_uses_latest_account_and_converges` 双顺序 4 个用例在新重算函数下继续验证阻塞于消息行后按最新 `account_id` 判定，终态断言完整。
- AC-0005：TICK-VALID，re_verified。既有顺序路径、位置写入并发用例与只更新 `scan_eligible` 的断言保留；验证码相关套件 45 passed、并发套件 7 passed 与基线 schema 23 passed 记录齐全。

coverage = 5 / 5

verdict: PASS
