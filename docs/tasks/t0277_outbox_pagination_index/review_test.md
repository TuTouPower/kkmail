# Task review t0277（reviewer_focus: 测试）

- task：`t0277_outbox_pagination_index`
- spec：`docs/tasks/t0277_outbox_pagination_index/task.md`
- diff_anchor：`541c0e3f09a275c0f1f4c02744810c0a89b6cccf`
- target：`git diff 541c0e3f09a275c0f1f4c02744810c0a89b6cccf`
- round：1
- reviewed_at：2027-01-01T15:20:22+08:00

reviewed_scope: bd8363d089df8ff0

## Findings

无。

## 结论

- 改测方向复核：无。新增测试直接调用生产列表查询，从 SQLAlchemy 捕获 SQL 和绑定参数。基线排序输入 600 行超过页大小，未修改旧测试预期。
- 危险模式扫描：模块级 skipif 仅限无 PG 环境，`.scratch/e2e_t0277/cost.log` 确认两项均在真实 PG 执行。按节点类型检查行数和排序输入，已对照实际计划及 TOAST 正对照。未见删减断言、模拟生产逻辑、放宽容差或跳过失败。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：独立核对生产 SQL、HTTP 结果、执行计划与迁移演练。证据支持可见项分页成本和回执保留要求。依用户要求未重跑测试或构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_sparse_outbox_page_work_is_bounded` 逐页对照独立排序，覆盖相同时间、部分拒收及全隐藏。`.scratch/e2e_t0277/http.log` 和 `.scratch/http_page.py` 确认登录后连取 12 页共 600 项，第 13 页空。
- AC-0002：TICK-VALID，re_verified。`.scratch/e2e_t0277/compare.log` 与 `.scratch/e2e_t0277/toast.log` 对照 1600 与 20600 条样本，大样本基线首屏及深页扫描 20600 条，排序输入分别 600 和 100 条，最终两页均索引扫描 50 条，无排序。
- AC-0003：TICK-VALID，re_verified。`test_outbox_only_fetches_large_content_for_page_rows` 验证页外大字段零 TOAST 访问、翻到大字段页后访问增加。实测日志 `.scratch/e2e_t0277/toast.log` 中页外 11436032 字节时零访问，页内正对照 2800 次，HTTP 另查正文及附件字段未泄露。
- AC-0004：TICK-VALID，re_verified。`.scratch/restore.py` 与 `.scratch/e2e_t0277/restore.log` 验证跨库恢复、升级、降级与再升级，七状态记录及附件引用逐字段一致，未启动投递进程。迁移仅增删索引。`.scratch/e2e_t0277/pg.log` 确认新建库分页及结构检查通过。

coverage = 4 / 4

verdict: PASS
