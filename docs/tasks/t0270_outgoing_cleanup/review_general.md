# Task review t0270（reviewer_focus: 通用）

- task：`t0270_outgoing_cleanup`
- spec：`docs/tasks/t0270_outgoing_cleanup/task.md`
- diff_anchor：`a392fc05b1e51f07900d43ef798aea52ed3a7557`
- target：`git diff a392fc05b1e51f07900d43ef798aea52ed3a7557`
- round：2
- reviewed_at：2026-12-30T19:05:00+08:00

reviewed_scope: 4f8be720079590ff

## Round 2 (2026-12-30T19:05:00+08:00)

reviewed_scope: 4f8be720079590ff

## Findings

### t0270_gen_f0007 - 翻页耗尽状态在首屏刷新后重置

- 严重度：minor
- 锚点：行为缺陷；AC-0001 分页边界：已翻完全部历史后，新的首屏摘要到达会让「加载更早邮件」按钮重新出现并触发空页请求
- 位置：`src/frontend/src/components/composer.tsx:111-118`
- 问题：每次 `outgoing.data` 引用变化都会按首屏长度重算 `exhausted: head.length < pageSize`，忽略此前 `loadMore` 已设置 `exhausted: page.length < pageSize`。例如 60 条记录：首页 50 条、翻页拿到 10 条后按钮隐藏；随后有新邮件把首屏推回 50 条，`exhausted` 被重置为 `false`，按钮再次出现，点击后以最旧行游标请求得到空页才恢复。草稿面板删除后 `invalidateQueries` 同样触发该现象。
- 建议：首屏合并时不要把已耗尽的 `exhausted` 重置为 `false`，仅在显式重置面板/查询（切换面板或重新挂载）时复位；或记录已加载的最大页边界，以 `page.length < pageSize` 只由翻页结果和首次加载决定。

### t0270_gen_f0008 - 合并保留旧行导致离开筛选条件的行滞留列表

- 严重度：minor
- 锚点：行为缺陷；AC-0004 撤销行为：发件箱（`exclude_draft=true`）撤销等待邮件后，返回的 draft 行被合并进发件箱列表且不会被后续首屏刷新剔除
- 位置：`src/frontend/src/components/composer.tsx:113`、`src/frontend/src/components/composer.tsx:136-138`、`src/frontend/src/lib/composer.ts:19-27`
- 问题：`mergeOutgoingRows` 只按 id 覆盖/追加，从不删除 `previous` 中已不再属于当前筛选的行。撤销流程在发件箱面板把 `POST /undo` 返回的 `state: 'draft'` 行合并进 `rows`；随后首屏查询带 `exclude_draft=true` 不会返回该行，但合并仍保留它。正常情况下紧随其后的 `GET /{id}` 打开编辑器会切换面板清空状态，但若该请求失败（或打开前有可见间隔），发件箱列表会显示带「本地草稿」与「继续编辑」的草稿行；其他会话删除的记录同样会一直残留到面板切换。对边界的 `partial/rejected` 行保存为草稿时也有同样瞬时残留。
- 建议：合并前按当前面板筛选条件过滤旧行（草稿面板仅保留 `state === 'draft'`，发件箱剔除 draft），或对撤销/状态迁出筛选的行从累积列表移除，而不是只做并集。

### t0270_gen_f0009 - 前端按字符串比较 ISO 时间排序，混合精度会错序并影响游标

- 严重度：minor
- 锚点：行为边界；AC-0001 分页排序/游标：`updated_at` 序列化精度不一致时 `mergeOutgoingRows` 排序与后端 `(updated_at desc, id desc)` 不一致，末行游标可能选错导致跳过更旧记录
- 位置：`src/frontend/src/lib/composer.ts:23`
- 问题：排序直接比较 `a.updated_at < b.updated_at`。后端 UTC 时间在微秒为 0 时输出 `...T00:00:00Z`，非 0 时输出 `...T00:00:00.123456Z`；同为整秒时 `.` 的字典序小于 `Z`，带微秒的时间会被当成更旧。虽然当前写入路径 `datetime.now()` 命中整微秒的概率极低，但排序键不可靠且与后端真实时间序可能分叉，进而把非最旧行当成翻页游标。
- 建议：改为 `Date.parse(a.updated_at) - Date.parse(b.updated_at)` 数值比较，或统一后端输出精度后仍用数值比较。

### t0270_gen_f0010 - 历史回执行详情响应模型丢失 draft 原始内容

- 严重度：minor
- 锚点：行为缺陷；AC-0002 响应模型完整性：`GET /api/outgoing/{uid}` 对 `history=true` 回执行返回 `draft` 被 `Draft` 模型裁剪为空默认值
- 位置：`src/mail_core/api/outgoing.py:104-108`
- 问题：历史回执行 `content` 只有 `sender/sender_id/subject/history` 等字段，不含 Draft 的 `to/cc/bcc/text/files`。新增 `response_model=OutgoingDetail`（`draft: Draft`）后，Pydantic 忽略额外字段，返回的 `draft` 变成空草稿（`subject=""` 等），与改造前直接返回 `row.content` 的行为不同；虽然前端不会对 `history` 行调用详情接口，但公开响应契约对历史行失真。
- 建议：为历史回执定义独立响应模型（或仅对非历史行声明 Draft 响应），避免用草稿模型表达回执内容。

### t0270_gen_f0011 - 后端分页测试未覆盖 exclude_draft 保留非草稿与同时间戳游标

- 严重度：minor
- 锚点：测试覆盖；AC-0001：`exclude_draft` 仅断言全部为草稿时返回 `[]`，无法区分过滤正确与恒返回空；游标测试仅用不同 `updated_at`，未覆盖 `(updated_at, id)` 同时间戳并列边界
- 位置：`tests/mail_core/test_outgoing_pg.py:230-238`（尤其 `:237`）
- 问题：现有测试只创建两条草稿，并未验证 `exclude_draft=true` 会保留非草稿记录，也没验证 `state` 与 `exclude_draft` 组合及相同 `updated_at` 时按 id 降序的 keyset 边界；实现本身读代码正确，但回归保护不足。
- 建议：补一条非草稿记录断言 `exclude_draft=true` 仅返回它，并增加相同 `updated_at` 的两行按 `before_id` 翻页不重不漏的用例。

### t0270_gen_f0012 - 实施笔记残留旧分页参数与旧函数名

- 严重度：minor
- 锚点：文档一致性；实施笔记仍写 `state`/`limit`/`offset` 分页与 `mergeOutgoingPages`，与最终代码的 keyset 游标和 `mergeOutgoingRows` 不一致
- 位置：`docs/tasks/t0270_outgoing_cleanup/progress.md:34-35`
- 问题：Round 1 返工后实现已改为 `before_updated_at`/`before_id` 游标和 `mergeOutgoingRows`，但早期实施笔记未标注已被后续返工取代，阅读时易误判 API 契约。
- 建议：在对应笔记行注明已被 Round 1 返工取代，或改为当前参数与函数名。

## 结论

- 前轮 finding 复核（Round 2）：
    - `t0270_gen_f0001`：已消除。`src/mail_core/api/outgoing.py:69-90` 改为 `(updated_at desc, id desc)` keyset 游标且先子查询取页再关联摘要投影；`src/frontend/src/components/composer.tsx:107-127` 累积合并页面并在首屏刷新保留被挤出首屏的旧行；`tests/mail_core/test_outgoing_pg.py:217-240` 与 `composer.test.tsx:122-159` 有分页/首屏插入不丢行覆盖。残留的翻页按钮复位与旧行不裁剪副作用另记 `t0270_gen_f0007`、`t0270_gen_f0008`。
    - `t0270_gen_f0002`：已消除。已加载行纳入组件状态并按 id 合并（`composer.tsx:107-127`），撤销/保存/删除后即时更新列表并 `invalidateQueries` 全局失效（`:136-138`、`:152-153`、`:171-172`）；删除旧页草稿回归测试见 `composer.test.tsx:161-184`。
    - `t0270_gen_f0003`：已消除。`GET /api/outgoing` 增加 `exclude_draft` 过滤（`api/outgoing.py:61,73-74`），前端发件箱默认 `exclude_draft=true`、草稿面板 `state=draft`（`composer.tsx:95-100`）。后端测试仅验证空结果，覆盖不足见 `t0270_gen_f0011`。
    - `t0270_gen_f0004`：已消除。`discard` 声明 `response_model=bool` 并返回 `True`（`api/outgoing.py:156-163`），OpenAPI 与 `schema.ts` 已同步为 boolean 响应，测试断言 `discard.json() is True`（`test_outgoing_pg.py:51-52`）。
    - `t0270_gen_f0005`：仍存在（minor，已按遗留挂 `t0278`）。游标成对校验抛出的 `HTTPException(422, ...)` 与查询参数全局 422 handler 的文案/结构问题同属 `t0278` 范围，本轮不重复计 finding。
    - `t0270_gen_f0006`：仍存在（minor，已按遗留挂 `t0277`）。排序/状态索引与 JSONB 投影下推验证属 `t0277` 范围，本轮不重复计 finding。
- 本轮新发现：6 条（均为 minor，无 critical/important）
- 未进表的提示：`docs/tasks/t0278_outgoing_query_validation_message/task.md` 背景仍提及已移除的 `offset` 参数，属旁支草稿文档小瑕疵，不单独计 finding；本轮未发现范围外偏离或文件过大/复杂度阻塞问题。
- 总体判断：Round 1 四条 important 修复均已实质落地，无未解决的 critical/important，仅有 minor 遗留，可通过。
- 系统性 follow-up：既有 `t0277`（分页索引与投影下推验证）、`t0278`（查询参数 422 文案与 OpenAPI 结构）；本轮无需新增。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:58-101` 列表仅投影 JSONB 摘要列（`sender_id/sender/subject/history`，不返回 `draft/text`）并支持 `state`/`exclude_draft`/`limit`/`(updated_at,id)` 游标分页；`composer.tsx:94-127` 轮询 `limit=50&exclude_draft=true` 并按需翻页累积；`test_outgoing_pg.py:217-240` 与 `composer.test.tsx:122-184` 有投影、分页、首屏插入与旧页删除回归覆盖。
- AC-0002：TICK-VALID，re_verified。`api/outgoing.py:33-48,58,104,111,156,171,189` 为列表/详情/保存/删除/发送/撤销声明 `OutgoingSummary`/`OutgoingDetail`/`bool` 响应模型；`schemas/openapi.json` 与 `src/frontend/src/api/generated/schema.ts` 同步包含 `due_at`、`submitted_at`、`sender_id` 等完整字段；`lib/composer.ts:6-15` 复用生成类型（按只读约束未重跑 tsc，静态核对生成契约与类型定义一致）。
- AC-0003：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:119-205` 拆分 `_collect_uploads`/`_persist_uploads`/`_require_sender`/`_load_prepared_files` 后保留原有重复/空附件/配额/锁/收件人校验顺序；`tests/mail_core/test_outgoing.py` 保留地址、链接、容量超额既有用例。
- AC-0004：TICK-VALID，re_verified。`composer.tsx:40-79` 拆出 `OutgoingRow`/`ComposerFiles`，`:133-188` 与 `:364-368` 保持既有恢复、编辑、删除、撤销、附件重试交互；`composer.test.tsx` 既有与新增用例覆盖收发/附件重试/撤销窗口/删除；`.scratch/e2e_t0270/full_stack.log` 实测 16 passed，含草稿最小化、刷新续写与手机全屏。

coverage = 4 / 4

verdict: PASS
