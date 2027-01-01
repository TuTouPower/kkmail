# Task review t0275（reviewer_focus: 测试）

- task：`t0275_reader_compose_navigation`
- spec：`docs/tasks/t0275_reader_compose_navigation/task.md`
- diff_anchor：`a6548e76ee80dc9a9400354a4d6d2c99a3002ee2`
- target：`git diff a6548e76ee80dc9a9400354a4d6d2c99a3002ee2`
- round：1
- reviewed_at：2027-01-01T11:39:26+08:00

reviewed_scope: 3f7aa6e77c5271da

## Findings

### t0275_test_f0001 - 未验证本地待发送与服务商草稿隔离

- 严重度：important
- 锚点：AC-0011
- 位置：`tests/e2e/full_stack.spec.ts:735`、`tests/mail_core/test_outgoing_pg.py:35`
- 问题：实景续写只查看本地记录，接口用例只检查本地删除后详情返回 404。没有用例准备服务商草稿并检查本地保存、删除前后的远程列表或计数。若把本地待发送并入远程草稿查询或统计，上述断言全部仍通过。已发送副本缺失不重投的测试也没有验证两类目录隔离。
- 建议：用隔离账号准备服务商草稿与已发送记录，保存、删除本地待发送并保留一条本地回执，分别断言两个远程目录的标识集合及计数保持不变，未产生远程写入。

### t0275_test_f0002 - 返回行数无法验证会话查询实际扫描范围

- 严重度：important
- 锚点：AC-0014
- 位置：`tests/mail_core/test_correspondence.py:190-209`
- 问题：只在固定 250 封样本上累计 SELECT 的 cursor.rowcount。即使数据库逐条扫描全部关系再筛出两封信，返回行数仍小于 20。该断言能检测全量结果传回客户端，无法验证 AC 要求的查找开销。当前实景日志也未包含查询计划证据。
- 建议：固定两封关联信，分别在小样本及扩大无关邮件后的样本上捕获真实关系查询与参数。使用 EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) 检查实际扫描、过滤行数及循环次数，确认大样本没有按账号遍历关系。可仅保存这项定向实验的计划证据，不必重跑全套。

## 结论

- 改测方向复核：旧独立工具栏、弹窗、受理项跳转和默认单封入口均因契约改变退场。新场景覆盖标题几何、到期撤销、历史页删除、默认会话、回复确认及附件续写。新增 PG 条件与项目运行模式一致，已核对 .scratch/pg.log 和 .scratch/alias.log 的实际执行记录。未发现放宽超时或模拟被测逻辑。
- 实景核查：.scratch/e2e_t0275/full.log 含真实服务启动及首 14 例结果，相关第 10 至 14 例均通过。toolbar.log 有 3 例 Chromium 通过记录。未将中断的全套判作全绿。按用户要求未另行启动测试或构建。
- 本轮新发现：2 条 important。
- 未进表的提示：跨页首屏变化及刷新边界已有 t0279 承接。
- 总体判断：目录隔离缺直接证据，查询开销断言测量对象不符。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。reader_toolbar.spec.ts:6 实测长标题在 360px、1440px 不重叠且无溢出。
- AC-0002：TICK-VALID，re_verified。toolbar.log 核对窄屏更多操作，full_stack.spec.ts:842 操作链接、原文与返回。
- AC-0003：TICK-VALID，re_verified。full_stack.spec.ts:772 取消再回复，correspondence.test.tsx 检查提醒，test_reply_addresses_and_original_reference 校验目标去重。
- AC-0004：TICK-VALID，re_verified。MessageReader.test.tsx 覆盖会话失败仍显示原文，test_local_conversation_and_reply_draft 排除跨账号及同主题。
- AC-0005：TICK-VALID，re_verified。MessageReader.test.tsx 的 default thread expansion 核实标星目标和缓存顺序，MessageList.test.tsx 检查分页切回。
- AC-0006：TICK-VALID，re_verified。full_stack.spec.ts:794 发件人快筛、smoke.spec.ts:64 地址复制及 test_reader_alias_only_from_one_trusted_recipient_on_same_account 确认别名边界。
- AC-0007：TICK-VALID，re_verified。full_stack.spec.ts:735 最小化、切换、恢复编辑和附件，composer.test.tsx 保留发信身份。
- AC-0008：TICK-VALID，re_verified。full_stack.spec.ts:735 刷新后查看待发送并续写，local_outbox.test.tsx 核实历史页删除。
- AC-0009：TICK-VALID，re_verified。test_queue_undo_and_recovery 验证 10 秒、版本冲突和重启不重投，test_real_background_timer_survives_page_close 运行真实计时器。
- AC-0010：TICK-VALID，re_verified。test_partial_refusal_can_only_retry_rejected_address 与 local_outbox.test.tsx 核对受限重试、未知状态、只读回执及撤销。
- AC-0011：TICK-VOID，re_verified。test_versioned_drafts_and_file_ownership 未核对服务商目录及计数，见 t0275_test_f0001。
- AC-0012：TICK-VALID，re_verified。full_stack.spec.ts:735 分栏读正文不启动编辑，手机返回后明确续写。mailStore 清理收信选择并触发地址同步。
- AC-0013：TICK-VALID，re_verified。test_local_outbox_filters_accepted_before_limit 断言回执保留及分页前隐藏，local_outbox.test.tsx 核对选中项消失后返回列表。
- AC-0014：TICK-VOID，re_verified。correspondence.test.tsx 的遮码与正文去重有效，test_conversation_does_not_load_unrelated_headers 只测返回行数，见 t0275_test_f0002。

coverage = 14 / 14

verdict: FAIL

## Round 2 (2027-01-01T11:47:52+08:00)

reviewed_scope: 0c8ddd1860aa200f

### 结论

- t0275_test_f0001 已消除。`tests/mail_core/test_outgoing_pg.py:257` 建立真实远程草稿与已发送目录位置和统计，调用本地 PUT、DELETE，增加已受理回执，复查两个目录标识、计数和远程操作队列。
- t0275_test_f0002 已消除。`tests/mail_core/test_correspondence.py:213` 捕获业务查询与参数，实际执行 EXPLAIN ANALYZE，比较增加 3000 条无关记录前后扫描节点的行数、过滤行数和循环次数，同时检查缺失与歧义父项不会扩大结果。
- 改测方向复核：新增隔离、执行计划及冷启动身份测试均触达生产逻辑。PG 标记仅限依赖真实数据库的用例。无迁就实现或弱化断言。
- 实景复核：.scratch/e2e_t0275/related_pg.log 记录 5 例通过，stack_targeted.log 记录真实 IMAP 建号、发件箱与默认会话 3 例通过。合并首轮 toolbar.log 和 full.log 的相关结果核实。未自行重跑测试或构建。
- 本轮新发现：0 条。前轮两项已闭环。无额外 follow-up。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。reader_toolbar.spec.ts:6 验证 360px、1440px 长标题不遮挡且无横向溢出。
- AC-0002：TICK-VALID，re_verified。reader_toolbar.spec.ts:6 和 full_stack.spec.ts:842 操作更多菜单、复制链接、切换原文。
- AC-0003：TICK-VALID，re_verified。full_stack.spec.ts:772 取消再回复，correspondence.test.tsx 检查提醒，test_reply_addresses_and_original_reference 检查收件地址。
- AC-0004：TICK-VALID，re_verified。MessageReader.test.tsx 验证上下文失败时原信仍可读，test_local_conversation_and_reply_draft 核对账号与回复关系。
- AC-0005：TICK-VALID，re_verified。MessageReader.test.tsx 验证历史展开后的标星对象，MessageList.test.tsx 验证分页和切换顺序。
- AC-0006：TICK-VALID，re_verified。full_stack.spec.ts:794、smoke.spec.ts:64 与 test_reader_alias_only_from_one_trusted_recipient_on_same_account 覆盖快筛、复制及唯一可信地址。
- AC-0007：TICK-VALID，re_verified。composer.test.tsx 的 cold composer 验证延迟解析身份，full_stack.spec.ts:735 验证最小化恢复与附件。
- AC-0008：TICK-VALID，re_verified。full_stack.spec.ts:735 核对刷新后状态、正文和续写，local_outbox.test.tsx 触发历史页删除。
- AC-0009：TICK-VALID，re_verified。test_queue_undo_and_recovery 检查 10 秒、撤销、重复请求与重启，test_real_background_timer_survives_page_close 验证计时器。
- AC-0010：TICK-VALID，re_verified。test_partial_refusal_can_only_retry_rejected_address 和 local_outbox.test.tsx 核对受限重试、历史回执及撤销后续写。
- AC-0011：TICK-VALID，re_verified。test_local_edits_and_receipt_do_not_mutate_provider_folders 核实两个远程目录及远程操作队列不受本地编辑、删除与回执影响。
- AC-0012：TICK-VALID，re_verified。full_stack.spec.ts:735 检查只读分栏、移动端返回与明确续写，mailStore 导航清除收信目标。
- AC-0013：TICK-VALID，re_verified。test_local_outbox_filters_accepted_before_limit 检查受理回执保留与分页过滤，local_outbox.test.tsx 验证移除选中项回到列表。
- AC-0014：TICK-VALID，re_verified。test_conversation_lookup_plan_and_unresolved_parent_fanout 对比实际查询计划，correspondence.test.tsx 验证默认遮码与原文不重复。

coverage = 14 / 14

verdict: PASS
