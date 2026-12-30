# Task review t0253（reviewer_focus: 测试）

- task：`t0253_basic_composer`
- spec：`docs/tasks/t0253_basic_composer/task.md`
- diff_anchor：`6b8c49742b596dcebbbee230eb99d78a4c78adab`
- target：`git diff 6b8c49742b596dcebbbee230eb99d78a4c78adab`
- round：1
- reviewed_at：2026-12-30T12:04:29+08:00

reviewed_scope: a89cb3f5fd3c1331

## Findings

### t0253_test_f0001 - 替换后台调度后无法验证关页继续提交

- 严重度：important
- 锚点：AC-0014
- 位置：`tests/mail_core/test_outgoing_pg.py:59,82,122,139,159`、`tests/e2e/full_stack.spec.ts:692`
- 问题：所有正向排队测试都把 \_wait_and_send 换成空操作，手动调用 deliver。全栈浏览器用例止于刷新草稿。即使后端完全不注册后台任务，确认后关闭标签页使邮件永久停在等待态，现有用例仍通过。
- 建议：保留生产调度，隔离时钟和外部传输，确认后关页，核对到期仅提交一次、另一会话能读取结果。

### t0253_test_f0002 - 已发送入口缺少行为验证

- 严重度：important
- 锚点：AC-0020
- 位置：`src/frontend/src/components/composer.tsx:96-99`、`tests/mail_core/test_outgoing_pg.py:135-152`
- 问题：测试只重复读取本地结果。没有用例从结果点击查看已发送，真实 Gmail 回执只统计文件夹副本。即使入口误入当前收件账号，无法打开原发件账号副本，也不会失败。
- 建议：用两个账号从结果进入对应已发送目录，打开副本并重复进入、刷新，核对账号、内容及提交次数。

### t0253_test_f0003 - 已保存断言不能排除旧回执误确认

- 严重度：important
- 锚点：AC-0009
- 位置：`tests/e2e/full_stack.spec.ts:703`、`src/frontend/src/components/composer.tsx:147-153`
- 问题：保存 A 在途时输入 B，A 返回后无条件显示草稿已保存，此时 B 尚未持久化。当前测试只等待一次成功提示，不能证明提示对应最新输入。
- 建议：延迟第一份保存响应，输入第二版后释放旧响应，断言新版本获确认前不显示已保存，并验证失败保留输入及重试。

### t0253_test_f0004 - 单文件失败后重试仍提交全部未保存文件

- 严重度：important
- 锚点：AC-0005
- 位置：`src/frontend/src/components/composer.tsx:144-148,247`、`src/frontend/src/components/composer.test.tsx:47-59`
- 问题：同批添加两个文件、上传失败后，每个重试按钮均重新保存完整草稿，两个文件数据再次一起提交。现有单文件移除用例不能验证失败隔离。
- 建议：构造一项成功、一项失败，点击失败项重试，核对仅传该文件数据、正常项保持可用、总用量正确。

### t0253_test_f0005 - 替代迁移测试丢失旧表禁用断言

- 严重度：important
- 锚点：行为缺陷，旧表重新进入 ORM 及必需表集合时门禁不报警
- 位置：`tests/mail_core/test_baseline_unit.py` 已删除 test_required_tables_match_clean_slate_orm_metadata、`tests/mail_core/test_outgoing.py:50-54`
- 问题：新增两张表使旧 17 表断言失效，替代测试未约束新表数，且把原禁用的 account_patrol_state 换成 folder_patrol_status。若旧表同时加入 ORM 和 REQUIRED_TABLES，集合相等及当前排除断言均通过。
- 建议：在新用例核对 19 表或完整表集合，恢复 account_patrol_state 排除断言，保留新版本链验证。

## 结论

- 改测方向复核：sender_identity 仅补全输入类型。新增迁移使固定两版及 17 表的三个用例失效，完整版本链与单头已有替代，表集合覆盖缺失见 f0005。未见就地迁就实现改预期。
- 危险模式扫描：内部调度替换见 f0001。PG 条件跳过有外部依赖依据，.scratch/queue_coverage.log 记录九项通过。未见恒真、独占、注释断言、静默错误、条件弱化、阈值放宽或赋值冒充交互。
- 黑盒核查：.scratch/e2e_t0253/verified.log 记录隔离数据库、FastAPI、Worker、Chromium 和第十项草稿实测通过。scope.md 与两份投递回执范围一致。仅静态复核，未重跑、未发信。
- 本轮新发现：5 条
- 未进表的提示：可扩展网页粘贴和提醒取消、跨浏览器恢复、混合附件边界、在途重启、Graph 公开收件端密送隐私验证。Graph 请求含密送地址只能证明向服务商提交名单。
- 总体判断：后台调度、已发送导航和保存确认等缺少可信验证，旧表回归保护减弱。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。full_stack.spec.ts:692 验证最小化还原、正文和 360px 操作，composer.test.tsx:28 核对切换后身份。
- AC-0002：TICK-VALID，re_verified。lib/composer.test.ts:4 验证多地址及非法输入，组件粘贴后点击发送触发跨栏重复提示。
- AC-0003：TICK-VALID，re_verified。lib/composer.test.ts:10 验证链接及脚本拒绝，test_basic_letter_and_cid 检查连续换行。
- AC-0004：TICK-VALID，re_verified。lib/composer.test.ts:13 对空主题和提到附件的正文断言两条提醒。
- AC-0005：TICK-VOID，re_verified。f0004 所述多文件重试会重复提交整批数据。
- AC-0006：TICK-VALID，re_verified。test_limit 验证两通道上限及多一字节，组件测试核对超限禁发。
- AC-0007：TICK-VALID，re_verified。composer.test.tsx:47 验证切换 Graph 后文件保留、超限字节数及移除。
- AC-0008：TICK-VALID，re_verified。test_basic_letter_and_cid 独立解析 MIME，test_versioned_drafts_and_file_ownership 验证跨草稿拒绝及未登录限制。
- AC-0009：TICK-VOID，re_verified。f0003 旧响应会误确认新输入。
- AC-0010：TICK-VALID，re_verified。full_stack.spec.ts:692 刷新后根据主题重开持久草稿并核对附件和收件地址。
- AC-0011：TICK-VALID，re_verified。test_versioned_drafts_and_file_ownership 验证旧版本返回 409，test_submit_rechecks_permission_and_does_not_replay 验证禁用后仍可保存。
- AC-0012：TICK-VALID，re_verified。test_shared_attachment_gc_and_csrf 删除一份草稿后检查共享文件引用及回收资格。
- AC-0013：TICK-VALID，re_verified。test_queue_undo_and_recovery 检查十秒期限、重复请求冲突和撤销后不提交。
- AC-0014：TICK-VOID，re_verified。旧密钥和 CSRF 拒绝有断言，关页后调度被替换，见 f0001。
- AC-0015：TICK-VALID，re_verified。test_smtp_result_and_privacy 解析公开报头，test_graph_submission_and_unknown_result 解析 Graph 提交内容，另有两份自收回执佐证正文和附件。
- AC-0016：TICK-VALID，re_verified。test_partial_refusal_can_only_retry_rejected_address 验证拒绝集合与重试限制，test_outbox_retains_outcome_without_sent_folder 覆盖其余状态。
- AC-0017：TICK-VALID，re_verified。test_queue_undo_and_recovery 验证恢复等待项后状态未知且旧任务不重放，Graph 超时测试核对未知结果。
- AC-0018：TICK-VALID，trust_prior。依赖 .scratch/e2e_t0253/gmail_delivery.log 和 graph_consented_delivery.log 的本人身份、收件主题、链接、CID 和附件回执。
- AC-0019：TICK-VALID，re_verified。test_outbox_retains_outcome_without_sent_folder 验证账号、带时区提交时间和服务商结果。
- AC-0020：TICK-VOID，re_verified。f0002 缺少结果导航及重复进入后的副本验证。
- AC-0021：TICK-VALID，re_verified。test_outbox_retains_outcome_without_sent_folder 在无已发送目录下重复读取结果，核对状态和单次提交。

coverage = 20 / 21

verdict: FAIL

## Round 2 (2026-12-30T12:10:52+08:00)

reviewed_scope: c591e2ce4e16c92f

### Findings

无新增。

### 结论

- t0253_test_f0001 已消除。tests/mail_core/test_outgoing_pg.py:172 经生产 enqueue 注册 BackgroundTasks，执行真实计时及投递流程，核对单次提交、受理结果及不早于期限。该测试从函数入口提交，关闭的是创建草稿用的 TestClient，未模拟浏览器网络断连。
- t0253_test_f0002 已消除。src/frontend/src/components/composer.test.tsx:79 实际点击两次并检查目标账号、目录和零写请求，既有 viewScope.test.ts:14 核对账号筛选。
- t0253_test_f0003 已消除。composer.test.tsx:61 延迟返回第一份保存响应，再核对第二版文本和状态。生产保存按序执行，只有当前快照能更新已保存提示。
- t0253_test_f0004 已消除。composer.test.tsx:98 首次上传返回 400，随后另一项成功，再点击重试，按顺序校验三次请求内文件数据分别为第一项、第二项、第一项。
- t0253_test_f0005 已消除。tests/mail_core/test_outgoing.py:50-55 核对 19 张表、ORM 与必需表一致、account_patrol_state 等旧表禁用。
- 改测方向复核：无迁就实现改测。删除旧基线测试有迁移依据，新用例补齐原有约束。保留之前的局部调度隔离用例，同时新增生产计时路径。未发现新增弱化、跳过、恒真、静默错误或调高阈值掩盖失败。
- 黑盒核查：.scratch/e2e_t0253/round_two.log 记录 Chromium 十项通过，含第十项真实草稿编辑、持久化、恢复与窄屏验证。两份外部自收回执沿用首轮，未重复发信。
- 本轮新发现：0 条
- 未进表的提示：后续可补浏览器关闭后的 HTTP 生命周期，以及真实已发送副本打开后刷新。当前分别由后台任务、导航与查询范围分层覆盖。
- 总体判断：首轮五项阻断均消除，未见新增阻断。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。full_stack.spec.ts:692 验证最小化还原、正文和 360px 操作，composer.test.tsx:28 核对切换后身份。
- AC-0002：TICK-VALID，re_verified。lib/composer.test.ts:4 验证多地址及非法输入，组件粘贴后点击发送触发跨栏重复提示。
- AC-0003：TICK-VALID，re_verified。lib/composer.test.ts:10 验证链接及脚本拒绝，test_basic_letter_and_cid 检查连续换行。
- AC-0004：TICK-VALID，re_verified。lib/composer.test.ts:13 对空主题和提到附件的正文断言两条提醒。
- AC-0005：TICK-VALID，re_verified。composer.test.tsx:98 核对双文件部分失败后重试请求只含失败项数据，lib/composer.test.ts:18 核对正文引用移除。
- AC-0006：TICK-VALID，re_verified。test_limit 验证两通道上限及多一字节，组件测试核对超限禁发。
- AC-0007：TICK-VALID，re_verified。composer.test.tsx:47 验证切换 Graph 后文件保留、超限字节数及移除。
- AC-0008：TICK-VALID，re_verified。test_basic_letter_and_cid 独立解析 MIME，test_versioned_drafts_and_file_ownership 验证跨草稿拒绝及未登录限制。
- AC-0009：TICK-VALID，re_verified。composer.test.tsx:61 在旧请求返回后断言第二版输入保留且未显示已保存，全栈用例另核实成功持久化。
- AC-0010：TICK-VALID，re_verified。full_stack.spec.ts:692 刷新后根据主题重开持久草稿并核对附件和收件地址。
- AC-0011：TICK-VALID，re_verified。test_versioned_drafts_and_file_ownership 验证旧版本返回 409，test_submit_rechecks_permission_and_does_not_replay 验证禁用后仍可保存。
- AC-0012：TICK-VALID，re_verified。test_shared_attachment_gc_and_csrf 删除一份草稿后检查共享文件引用及回收资格。
- AC-0013：TICK-VALID，re_verified。test_queue_undo_and_recovery 检查十秒期限、重复请求冲突及撤销后不提交，composer.test.tsx:116 检查过期入口隐藏。
- AC-0014：TICK-VALID，re_verified。test_real_background_timer_survives_page_close 执行真实后台任务，核对提交次数及期限。test_shared_attachment_gc_and_csrf 和 test_submit_rechecks_permission_and_does_not_replay 核对权限。
- AC-0015：TICK-VALID，re_verified。test_smtp_result_and_privacy 解析公开报头，test_graph_submission_and_unknown_result 解析 Graph 提交内容，另有两份自收回执佐证正文和附件。
- AC-0016：TICK-VALID，re_verified。test_partial_refusal_can_only_retry_rejected_address 验证只允许重试拒收地址，test_retry_keeps_prior_receipt_and_clears_rejected_list 核对历史回执与新结果隔离。
- AC-0017：TICK-VALID，re_verified。test_queue_undo_and_recovery 验证恢复等待项后状态未知且旧任务不重放，Graph 超时测试核对未知结果。
- AC-0018：TICK-VALID，trust_prior。依赖 .scratch/e2e_t0253/gmail_delivery.log 和 graph_consented_delivery.log 的本人身份、收件主题、链接、CID 和附件回执。
- AC-0019：TICK-VALID，re_verified。test_outbox_retains_outcome_without_sent_folder 验证账号、带时区提交时间和服务商结果。
- AC-0020：TICK-VALID，re_verified。composer.test.tsx:79 连续两次从 A 账号点击 B 的结果，核对进入 B 的 sent 视图且无写请求，lib/viewScope.test.ts:14 验证对应邮件查询范围。
- AC-0021：TICK-VALID，re_verified。test_outbox_retains_outcome_without_sent_folder 在无已发送目录下重复读取结果，核对状态和单次提交。

coverage = 20 / 21

verdict: PASS

## Round 3 (2026-12-30T12:16:52+08:00)

reviewed_scope: 055ac76168dea761

### Findings

无新增。

### 结论

- 前轮复核：t0253_test_f0001、t0253_test_f0002、t0253_test_f0003、t0253_test_f0004、t0253_test_f0005 均维持第二轮结论。
- 改测方向复核：无。本轮仅复核 progress.md:77 黑盒证据列表，三处顿号改为中文逗号。四条路径均对应第二轮核对过的非空文件，声明范围不变。
- 本轮新发现：0 条
- 未进表的提示：无新增
- 总体判断：分隔符修订不影响既有验证。以下沿用前轮独立静态复核和真实投递回执，未重新测试或发信。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。full_stack.spec.ts:692 验证最小化还原、正文和 360px 操作，composer.test.tsx:28 核对切换后身份。
- AC-0002：TICK-VALID，re_verified。lib/composer.test.ts:4 验证多地址及非法输入，组件粘贴后点击发送触发跨栏重复提示。
- AC-0003：TICK-VALID，re_verified。lib/composer.test.ts:10 验证链接及脚本拒绝，test_basic_letter_and_cid 检查连续换行。
- AC-0004：TICK-VALID，re_verified。lib/composer.test.ts:13 对空主题和提到附件的正文断言两条提醒。
- AC-0005：TICK-VALID，re_verified。composer.test.tsx:98 核对双文件部分失败后重试请求只含失败项数据，lib/composer.test.ts:18 核对正文引用移除。
- AC-0006：TICK-VALID，re_verified。test_limit 验证两通道上限及多一字节，组件测试核对超限禁发。
- AC-0007：TICK-VALID，re_verified。composer.test.tsx:47 验证切换 Graph 后文件保留、超限字节数及移除。
- AC-0008：TICK-VALID，re_verified。test_basic_letter_and_cid 独立解析 MIME，test_versioned_drafts_and_file_ownership 验证跨草稿拒绝及未登录限制。
- AC-0009：TICK-VALID，re_verified。composer.test.tsx:61 在旧请求返回后断言第二版输入保留且未显示已保存，全栈用例另核实成功持久化。
- AC-0010：TICK-VALID，re_verified。full_stack.spec.ts:692 刷新后根据主题重开持久草稿并核对附件和收件地址。
- AC-0011：TICK-VALID，re_verified。test_versioned_drafts_and_file_ownership 验证旧版本返回 409，test_submit_rechecks_permission_and_does_not_replay 验证禁用后仍可保存。
- AC-0012：TICK-VALID，re_verified。test_shared_attachment_gc_and_csrf 删除一份草稿后检查共享文件引用及回收资格。
- AC-0013：TICK-VALID，re_verified。test_queue_undo_and_recovery 检查十秒期限、重复请求冲突及撤销后不提交，composer.test.tsx:116 检查过期入口隐藏。
- AC-0014：TICK-VALID，re_verified。test_real_background_timer_survives_page_close 执行真实后台任务，核对提交次数及期限。test_shared_attachment_gc_and_csrf 和 test_submit_rechecks_permission_and_does_not_replay 核对权限。
- AC-0015：TICK-VALID，re_verified。test_smtp_result_and_privacy 解析公开报头，test_graph_submission_and_unknown_result 解析 Graph 提交内容，另有两份自收回执佐证正文和附件。
- AC-0016：TICK-VALID，re_verified。test_partial_refusal_can_only_retry_rejected_address 验证只允许重试拒收地址，test_retry_keeps_prior_receipt_and_clears_rejected_list 核对历史回执与新结果隔离。
- AC-0017：TICK-VALID，re_verified。test_queue_undo_and_recovery 验证恢复等待项后状态未知且旧任务不重放，Graph 超时测试核对未知结果。
- AC-0018：TICK-VALID，trust_prior。依赖 .scratch/e2e_t0253/gmail_delivery.log 和 graph_consented_delivery.log 的本人身份、收件主题、链接、CID 和附件回执。
- AC-0019：TICK-VALID，re_verified。test_outbox_retains_outcome_without_sent_folder 验证账号、带时区提交时间和服务商结果。
- AC-0020：TICK-VALID，re_verified。composer.test.tsx:79 连续两次从 A 账号点击 B 的结果，核对进入 B 的 sent 视图且无写请求，lib/viewScope.test.ts:14 验证对应邮件查询范围。
- AC-0021：TICK-VALID，re_verified。test_outbox_retains_outcome_without_sent_folder 在无已发送目录下重复读取结果，核对状态和单次提交。

coverage = 20 / 21

verdict: PASS
