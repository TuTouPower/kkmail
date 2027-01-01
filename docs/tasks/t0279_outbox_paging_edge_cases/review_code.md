# Task review t0279（reviewer_focus: 代码）

- task：`t0279_outbox_paging_edge_cases`
- spec：`docs/tasks/t0279_outbox_paging_edge_cases/task.md`
- diff_anchor：`b98c4b04c378ba2eab63cf8a77709f3fe93c08dc`
- target：`git diff b98c4b04c378ba2eab63cf8a77709f3fe93c08dc`
- round：1
- reviewed_at：2027-01-01T16:26:18+08:00

reviewed_scope: f17201b606e39c71

## Findings

### t0279_code_f0001 - 刷新过程中仍可见的选中项跨页移动导致详情误关

- 严重度：important
- 锚点：AC-0004，仅关闭失效项，不影响仍可见的选中项。
- 位置：`src/frontend/src/components/local_outbox.tsx:50-56,115-123`，`src/mail_core/mail/application/outgoing.py:240-244`
- 问题：已加载 51 项，选中最后一封发送中邮件。刷新首屏取回 51 条却仅保留前 50 条；随后第 51 条改成部分拒收，更新时间变新进入首屏。用先前第 50 条游标查询尾页将得到空数组，合并结果缺少这条仍可见记录。此时直接调用 back，下一轮即使找回行也不能恢复选择。
- 建议：刷新时校验页间前探记录是否与下一页衔接，失配则重新获取一致范围；或在因缺席而清空选择前核实当前项确已失效并处理可见项移动。

### t0279_code_f0002 - 手机删除后刷新失败使用户困在空详情

- 严重度：important
- 锚点：行为缺陷，删除成功后网络中断，手机无法返回或重试。关联 AC-0005 与上下文的局部更新失败可重试要求。
- 位置：`src/frontend/src/components/local_outbox.tsx:119-123,147-159,184`，`src/frontend/src/design-system/components.css:1597-1602`
- 问题：DELETE 成功后同步移除缓存行并启动刷新。刷新在途时 isFetching 阻止 back，失败后 isSuccess 为假，详情只显示未选择邮件。返回按钮随 OutboxDetail 卸载，移动端列表隐藏，无法手动刷新或返回。网络持续失败时状态无法恢复。
- 建议：删除成功时检查当前选中标识，匹配就立即回列表，不依赖后续刷新成功。保留其他选中项。

## 结论

- 本轮新发现：2 条。
- 未进表的提示：手算 readPage 与 act 的圈复杂度约 10 和 12，可拆分职责。实现文件最大 200 行，测试文件最大 177 行，未达文件阈值。
- 总体判断：安全、契约、性能、架构与文档未见额外阻塞；并发一致性和失败恢复仍有问题。已核对三份实景日志，未运行测试或构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:69-79` 的可见过滤先于 LIMIT，real.log 验证 400 条隐藏、101 条可见。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:33-49` 保留原时间戳和 ID；real.log 核对微秒游标与 SQL 全排序。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:50-60` 前探判尾并沿旧边界补读，preview.log 含 50、51、100 条。
- AC-0004：TICK-VOID，re_verified。两次请求之间更新的尾项可被误判为已隐藏，见 t0279_code_f0001。
- AC-0005：TICK-VOID，re_verified。缓存移除后刷新失败可导致手机详情无返回路径，见 t0279_code_f0002。

coverage = 5 / 5

verdict: FAIL

## Round 2 (2027-01-01T16:28:38+08:00)

reviewed_scope: b9690b615ee7bdc7

### 前轮 finding 复核

- t0279_code_f0001（important）：修复不彻底。`src/frontend/src/components/local_outbox.tsx:53-59,131-139` 仅比较相邻页的第一项。已加载 52 项、选中第 52 项时，首屏返回后第 52 项更新为部分拒收并移至首屏，第 51 项仍然是下一页第一项，前探校验成功。此时刷新合并结果只有 51 项，仍会错误调用 back。建议将选中项消失作为独立校验条件，在确认已受理或不存在后再关闭，仍可见则重读。
- t0279_code_f0002：已消除。`src/frontend/src/components/local_outbox.tsx:161-164` 在 DELETE 成功且仍选中本条时立即返回，先于取消、刷新请求。

### 结论

- 本轮新发现：0 条。前轮 1 条仍阻塞。
- 未进表的提示：实现最大 217 行，测试最大 219 行；readPage 约 14 个独立路径。安全、契约、性能、架构与文档未见新增阻塞。
- 总体判断：仍存在非页首行跨页移动时误关详情的问题。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:69-79` 可见过滤先于取页，real2.log 确认隐藏 400 条。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:33-51` 保留原始游标，real2.log 时间精确至微秒。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:58-67` 尾页补读覆盖原边界，preview.log 含整页与尾页场景。
- AC-0004：TICK-VOID，re_verified。非页首行移至首屏仍有误关详情风险，见 t0279_code_f0001。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:160-176` 删除后立即返回并取消旧请求，撤销成功替换当前项，详情仅重试 GET。

coverage = 5 / 5

verdict: FAIL

## Round 3 (2027-01-01T16:30:40+08:00)

reviewed_scope: 47740f2541e974b6

### 前轮 finding 复核

- t0279_code_f0001：已消除。`src/frontend/src/components/local_outbox.tsx:42-51,72-79,94-111` 汇总已读页中是否包含选中项，若多次读取后未找到，按标识独立确认。第 52 项跨过游标移至首屏且仍可见时，丢弃本轮不一致数据并重新取页。确认受理或 404 后才允许该次刷新移除选择。
- t0279_code_f0002：已消除。`src/frontend/src/components/local_outbox.tsx:185-188` 删除成功立即比对选中标识，命中则返回列表，后续读取失败不影响返回。

### 结论

- 本轮新发现：0 条。
- 未进表的提示：实现文件最大 241 行，测试最大 244 行。readPage 手算约 18 个路径，建议后续按翻页和刷新拆分条件；未发现由此导致的行为缺陷。
- 总体判断：正确性、安全、契约、性能、架构、健壮性、文档及规格均已核查。两项阻塞均已修复，未见新增阻塞。静态复核与日志核查，未运行测试和构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:69-79` 在取页前排除全部受理项，real3.log 确认 400 条隐藏、101 条可见。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:34-37,48-53` 保留微秒与原始游标，real3.log 显示 26 和 1 微秒两个实际游标、全排序一致。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:71-85` 通过前探判尾并补齐旧范围，preview.log 覆盖整页和 50+1。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:42-51,69-79,107-120` 检查前探项和非边界选中项，取消旧请求并按标识去重；移动到首屏的部分拒收项不会因本轮缺席被关闭。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.tsx:172-201` 撤销和删除成功后取消旧读取再更新缓存，删除当前项立即退出，详情仅重试读取。

coverage = 5 / 5

verdict: PASS
