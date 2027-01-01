# Task review t0280（reviewer_focus: 测试）

- task：`t0280_outgoing_history_detail_model`
- spec：`docs/tasks/t0280_outgoing_history_detail_model/task.md`
- diff_anchor：`ee93284569fcbedc0fc7c97e10fe98898242d25b`
- target：`git diff ee93284569fcbedc0fc7c97e10fe98898242d25b`
- round：1
- reviewed_at：2027-01-01T16:38:50+08:00

reviewed_scope: f59635a689c3fad7

## Findings

零发现。

## 结论

- 改测方向复核：无。两份测试文件仅新增用例，未删除、反转、弱化或跳过既有断言。历史回执测试控制延迟调度及服务商返回值，直接执行生产 deliver、真实路由与数据库写入。受测的历史生成、访问控制、序列化和校验分支均未替换。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：已核对安全、正确性、契约、资源、可维护性、失败反馈及测试与规格。未发现危险模式。已检查 `.scratch/browser.py`、`.scratch/real.cjs` 及两份进程日志，真实浏览器执行登录、点击、填入及保存，并再次读取持久化结果。未重跑测试或构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/mail_core/test_outgoing_pg.py:295` 分别构造部分和明确拒收，删除重试草稿后按独立标识读取回执，比较原记录七项字段及摘要全文，排除虚构 draft。
- AC-0002：TICK-VALID，re_verified。`test_versioned_drafts_and_file_ownership` 验证附件与续写，`test_receipt_detail_survives_retry_deletion_and_rejects_writes` 验证匿名 401、四类写入 409、回执不变及投递次数。`.scratch/e2e_t0280/browser.log` 记录普通草稿续写一次 PUT 且无发送。
- AC-0003：TICK-VALID，re_verified。`test_outgoing_validation_contract_and_redaction` 遍历非法筛选、页大小、两类游标值与单边游标、路径、修订号及原信操作，逐个核对 422 与对应提示。
- AC-0004：TICK-VALID，re_verified。`tests/mail_core/test_outgoing_pg.py:331` 还覆盖非法附件、正文与非法参数标记不回显、唯一字符串 detail 及其他邮件路由仍返回数组，实测见 `.scratch/e2e_t0280/pg_final.log`。
- AC-0005：TICK-VALID，re_verified。`test_outgoing_validation_contract_and_redaction` 对照出站路由 422 模型与详情布尔常量分支；`src/frontend/src/api/generated/schema.ts:1799` 和 `:1834` 与此一致。`src/frontend/src/components/local_outbox.test.tsx:246` 在摘要过时时验证历史详情无可编辑入口且只发生读取，真实回执与摘要亦经浏览器核对。

coverage = 5 / 5

verdict: PASS

## Round 2 (2027-01-01T16:41:32+08:00)

reviewed_scope: b4635c63bd1ef47c

### 复核结论

- 前轮测试轴零发现。复核代码轴修复，数字时间戳、纯日期、无时区值与非标准分隔均新增真实路由拒绝断言，合法 UTC 及带偏移微秒时间保留正确取页。普通草稿展示提取后仍受历史分支限制。
- 改测方向复核：无迁就实现。只增覆盖，未跳过、删除或弱化原断言。安全、正确性、接口兼容、资源、维护性、异常反馈、测试与规格均复查，未发现新增风险。
- 本轮新发现：0 条。未进表提示及系统性 follow-up 均无。
- 实景证据：`.scratch/e2e_t0280/pg2.log` 记录 9 项通过，`.scratch/e2e_t0280/browser2.log` 与 Chromium 操作脚本相符；未重跑测试或构建。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_receipt_detail_survives_retry_deletion_and_rejects_writes` 逐项核对两种拒收回执，原草稿删除后按独立标识读回完整摘要且无草稿。
- AC-0002：TICK-VALID，re_verified。上述用例核对 401、四类写入 409、回执不变及投递次数，`test_versioned_drafts_and_file_ownership` 与浏览器续写核对普通草稿。
- AC-0003：TICK-VALID，re_verified。`test_outgoing_cursor_requires_zoned_date_time_and_preserves_offset` 覆盖新游标边界与微秒正例，`test_outgoing_validation_contract_and_redaction` 覆盖其他输入位置。
- AC-0004：TICK-VALID，re_verified。`tests/mail_core/test_outgoing_pg.py:331` 校验出站错误唯一字符串字段、无敏感原值及其他路由错误数组，新增游标测试亦断言不回显。
- AC-0005：TICK-VALID，re_verified。出站 OpenAPI 双分支、生成客户端布尔常量与 `DraftContent` 非历史类型一致，`src/frontend/src/components/local_outbox.test.tsx:246` 与实景写请求监听共同验证历史只读。

coverage = 5 / 5

verdict: PASS
