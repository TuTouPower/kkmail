# Task review t0279（reviewer_focus: 测试）

- task：`t0279_outbox_paging_edge_cases`
- spec：`docs/tasks/t0279_outbox_paging_edge_cases/task.md`
- diff_anchor：`b98c4b04c378ba2eab63cf8a77709f3fe93c08dc`
- target：`git diff b98c4b04c378ba2eab63cf8a77709f3fe93c08dc`
- round：1
- reviewed_at：2027-01-01T16:26:11+08:00

reviewed_scope: f17201b606e39c71

## Findings

无。

## 结论

- 改测方向复核：无迁就实现。旧删除用例固定返回 50 条，无法表示多读一条的分页契约。替换场景保留实际删除、旧项消失与过期撤销断言，并增加在途旧页响应。尾页参数化测试中仅超过 50 条的固定样本翻页，所有样本均无条件核对完整行序列和末页按钮。未见跳过、恒真断言、错误屏蔽、容差扩大或模拟生产组件。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：核对了安全、正确性、接口、查询成本、测试边界、失败处理、文档与规格。真实 PostgreSQL 测试使用独立排序基准，浏览器通过实际按钮操作并验证响应后的界面。已核对 `.scratch/browser.py`、`.scratch/real.cjs` 和 `.scratch/e2e_t0279/` 内真实进程、受控浏览器及数据库日志。未重跑测试或构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_sparse_outbox_page_work_is_bounded` 比对 600 条可见记录和全部受理后的空集，`real.log` 证实 400 条已受理记录未挤占前页。
- AC-0002：TICK-VALID，re_verified。`test_outbox_cursor_keeps_microseconds_and_id_ties` 比对 50、50、1 条逐页标识及时间和独立 SQL 排序，`real.log` 记录 26 微秒和 1 微秒游标。
- AC-0003：TICK-VALID，re_verified。`tests/e2e/outbox_pagination.spec.ts:18` 对 50、51、100 条记录分别刷新，断言完整顺序、无额外空页、无尾页按钮。`preview.log` 记录三例通过。
- AC-0004：TICK-VALID，re_verified。`tests/e2e/outbox_pagination.spec.ts:45` 延迟历史页并移除首尾两条记录，核查详情关闭、迟到响应不恢复旧项、新选中详情与三类异常状态仍可读。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/local_outbox.test.tsx:44` 核查删除后释放旧页不复现，`an undo followed by a failed detail read retries only the read` 核查单次撤销、详情重试、可编辑和唯一行，浏览器再核对写请求清单。

coverage = 5 / 5

verdict: PASS

## Round 2 (2027-01-01T16:28:43+08:00)

reviewed_scope: b9690b615ee7bdc7

### Findings

无。

### 结论

- 前轮复核：测试轴首轮零发现。代码轴 t0279_code_f0001 与 t0279_code_f0002 的复现均在 `.scratch/red2.log` 先失败，`.scratch/box_final.log` 显示修复后 10 例通过。新增用例在相邻请求中移动记录并断言首行、总数和选择；删除后模拟断网，断言回到列表且清空标识。复核前探失配重读与成功删除后立即退出匹配详情两处实现。
- 改测方向复核：无迁就实现。新增网络边界模拟，原有行为断言保留，未发现跳过、弱化、扩大容差或绕过交互。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：核对真实数据库分页、浏览器响应和组件竞态证据，五项均通过。未重跑测试和构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_sparse_outbox_page_work_is_bounded` 核对全部隐藏空集和稀疏页，`.scratch/e2e_t0279/real2.log` 确认隐藏 400 条后仍能逐页读完 101 项。
- AC-0002：TICK-VALID，re_verified。`test_outbox_cursor_keeps_microseconds_and_id_ties` 与 SQL 全序比对，真实浏览器游标保留 26 微秒和 1 微秒。
- AC-0003：TICK-VALID，re_verified。`tests/e2e/outbox_pagination.spec.ts:18` 核对三档末页刷新后的完整顺序、无空请求与无加载按钮，`.scratch/e2e_t0279/preview.log` 对应通过。
- AC-0004：TICK-VALID，re_verified。`a selected tail moving to the head between refresh requests stays open` 复核仍可见项跨页后继续选中，受控浏览器复核首尾项隐藏、迟到请求与异常状态。
- AC-0005：TICK-VALID，re_verified。`deleting the selected draft exits mobile detail even if the next list read fails` 验证失败时仍可回列表，另核查旧页释放后无复现、撤销重读不重复写入的断言。

coverage = 5 / 5

verdict: PASS

## Round 3 (2027-01-01T16:30:45+08:00)

reviewed_scope: 47740f2541e974b6

### Findings

无。

### 结论

- 前轮复核：测试轴前两轮零发现。代码轴 t0279_code_f0001 补充非边界移动场景。第 52 条跨页移至首位时第 51 条没有变化，独立读取仍可见的选中项使不完整刷新失效。新增组件测试确认首行、52 条总数及选中标识，红灯记录见 `.scratch/red3.log`。原 51 条边界场景及 t0279_code_f0002 删除后断网用例保留。
- 改测方向复核：无迁就实现。浏览器模拟中，全部受理记录从可见列表移出后仍可读取受理状态，与保留后台回执的契约一致。无断言降级、条件跳过、超时放大或模拟生产分页流程。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：本轮核对目标测试、生产读取路径和最新实测证据，5 项有效。未重跑测试或构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_sparse_outbox_page_work_is_bounded` 验证稀疏页、全隐藏空集；`.scratch/e2e_t0279/real3.log` 确认 400 条已受理记录不占可见页。
- AC-0002：TICK-VALID，re_verified。`test_outbox_cursor_keeps_microseconds_and_id_ties` 对比独立完整排序，真实浏览器按 50、50、1 加载，游标为 26 微秒与 1 微秒。
- AC-0003：TICK-VALID，re_verified。`tests/e2e/outbox_pagination.spec.ts:18` 实际点击刷新并核对 50、51、100 三档行序和尾页请求，`.scratch/e2e_t0279/preview.log` 全部通过。
- AC-0004：TICK-VALID，re_verified。`a non-boundary selected tail moving to the head between refresh requests stays open` 验证第 52 项跨页更新仍保持选中，浏览器延迟响应场景覆盖已受理隐藏与可见异常状态。
- AC-0005：TICK-VALID，re_verified。`tests/e2e/outbox_pagination.spec.ts:45` 检查撤销后独立重读、可编辑、写请求次数和删除；组件保留删除后旧响应不恢复与刷新失败仍可回列表的断言。

coverage = 5 / 5

verdict: PASS
