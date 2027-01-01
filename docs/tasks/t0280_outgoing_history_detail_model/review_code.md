# Task review t0280（reviewer_focus: 代码）

- task：`t0280_outgoing_history_detail_model`
- spec：`docs/tasks/t0280_outgoing_history_detail_model/task.md`
- diff_anchor：`ee93284569fcbedc0fc7c97e10fe98898242d25b`
- target：`git diff ee93284569fcbedc0fc7c97e10fe98898242d25b`
- round：1
- reviewed_at：2027-01-01T16:39:03+08:00

reviewed_scope: f59635a689c3fad7

## Findings

### t0280_code_f0001 - 数字时间游标仍会通过日期格式校验

- 严重度：important
- 锚点：AC-0003 要求无效游标格式返回 422。
- 位置：`src/mail_core/api/outgoing.py:101`、`schemas/openapi.json:6751-6756`
- 问题：登录后 GET `/api/outgoing?before_updated_at=1700000000&before_id=00000000-0000-0000-0000-000000000001`。OpenAPI 声明 date-time，但 Pydantic 默认 val_temporal_unit=infer 接受数字字符串，解析成 UTC 时间后仍满足 AwareDatetime 的时区约束。两个字段齐全，业务校验也直接放行，走列表查询而非返回 422。静态核查了本地 Pydantic 的 config.py:603-613 及 types.py:2322-2336。
- 建议：解析前限制为带时区的日期时间字符串，保留微秒和偏移量，覆盖成对数字时间游标并检查安全错误提示。

### t0280_code_f0002 - 详情渲染分支进一步集中

- 严重度：minor
- 锚点：圈复杂度标准。
- 位置：`src/frontend/src/components/local_outbox.tsx:167-243`
- 问题：OutboxDetail 新增历史判定、历史提示与草稿显示守卫。按条件渲染、三元和短路分支手算约 17，未计内层 act。维护历史与普通详情互斥展示时需要核对多处条件。
- 建议：抽取仅接收草稿的正文和附件展示组件，让历史行直接绕开该组件。

## 结论

- 本轮新发现：2 条。
- 未进表的提示：手写源码最大 314 行，测试最大 371 行。OpenAPI 与生成客户端为生成物，未计规模。内部 act 分支较多，可随展示职责拆分核查。
- 总体判断：历史回执与安全错误结构成立，数字时间游标未被拒绝。已核对安全、正确性、类型契约、资源、维护性、异常与文档。未发现新增权限绕行或投递副作用。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:140-146,166-177` 按独立标识保留只读摘要，历史行不返回草稿。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:25-28,47-56,140-146` 保留会话限制、草稿和历史写保护，`.scratch/e2e_t0280/browser.log` 显示续写一次且未发送。
- AC-0003：TICK-VOID，re_verified。`src/mail_core/api/outgoing.py:101-105` 对数字时间游标仍放行，见 t0280_code_f0001。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/api/app.py:161-168` 和 `src/mail_core/api/outgoing.py:30-43` 对出站校验使用固定文案，不回显原始输入。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/api/generated/schema.ts:1799-1843,4003` 布尔字面量与两个响应分支一致，`src/frontend/src/components/local_outbox.tsx:178-181,231-239` 拦截历史编辑与重试。

coverage = 5 / 5

verdict: FAIL

## Round 2 (2027-01-01T16:41:17+08:00)

reviewed_scope: b4635c63bd1ef47c

### 前轮 finding 复核

- t0280_code_f0001：已消除。出站列表先以 BeforeValidator 限制带时区时间文本，再使用 AwareDatetime 校验日期。成对传入整数或小数时间戳均被拒绝，保留微秒和时区偏移。核对 `tests/mail_core/test_outgoing_pg.py:374-386` 及 `.scratch/e2e_t0280/pg2.log`。
- t0280_code_f0002：已消除。`src/frontend/src/components/local_outbox.tsx:238-252` 抽取 DraftContent，类型只接受普通草稿分支，历史不渲染正文与附件。

### 结论

- 本轮新发现：0 条。
- 未进表的提示：详情操作仍有较多分支，未发现新增行为缺陷。实现和测试均低于文件体积阈值，生成物不计。
- 总体判断：复核实现、权限与脱敏、契约、性能、维护性、异常路径及文档，五项验收均成立。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:152-158,178-186` 独立历史标识只返回摘要，重试草稿删除后仍可读取。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:25-29,49-57,152-158` 会话、历史写保护和普通详情分支完整，`.scratch/e2e_t0280/browser2.log` 确认续写只提交一次 PUT。
- AC-0003：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:31-45,96-118` 严格识别日期游标并按位置区分筛选、大小、游标、标识、修订号与操作错误。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/api/app.py:161-168` 仅出站域选择受控提示，校验响应不包含原始输入。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/api/generated/schema.ts:1799-1843,4003-4012` 布尔分支及统一 422 模型与实现一致，`local_outbox.tsx:178-181,231-238` 阻止历史回执进入编辑。

coverage = 5 / 5

verdict: PASS
