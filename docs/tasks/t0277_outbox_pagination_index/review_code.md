# Task review t0277（reviewer_focus: 代码）

- task：`t0277_outbox_pagination_index`
- spec：`docs/tasks/t0277_outbox_pagination_index/task.md`
- diff_anchor：`541c0e3f09a275c0f1f4c02744810c0a89b6cccf`
- target：`git diff 541c0e3f09a275c0f1f4c02744810c0a89b6cccf`
- round：1
- reviewed_at：2027-01-01T15:20:19+08:00

reviewed_scope: bd8363d089df8ff0

## Findings

无。

## 结论

- 本轮新发现：0 条。
- 安全、正确性及契约：`src/mail_core/api/outgoing.py:58-99` 沿用会话限制、参数验证、稳定复合游标和摘要响应。状态常量固定，未拼接外部输入。
- 性能、架构与健壮性：可见项索引谓词匹配生产查询，投影位于分页子查询外，执行一次查询并按上下文释放会话。迁移和模型定义一致，无回执写入、投递或数据清理。
- 文档与验证：架构和测试蓝图与查询边界一致。静态核对交付、计划和隔离环境证据，未重跑测试或构建。
- 未进表的提示：`src/mail_core/mail/storage/models.py` 656 行，本次新增 4 行索引声明。`src/mail_core/db/baseline.py` 481 行，行数未增加。变更函数手工估算无新增高复杂度分支。
- 总体判断：四项验收成立，未改变邮件状态与投递协议。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:69-98` 先过滤再按时间和标识降序取页。核对 `tests/mail_core/test_outbox_pagination_pg.py:51-74` 的基准与全隐藏条件，`.scratch/e2e_t0277/http.log` 记录 12 页 600 项与完整排序一致，第 13 页为空。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/storage/models.py:633-636` 部分索引与过滤条件一致。核对 `.scratch/e2e_t0277/compare.log` 和 `.scratch/e2e_t0277/toast.log`，大样本基线两页各扫描 20600 行，分别排序 600 和 100 行，最终两页各从索引取 50 行且无排序。
- AC-0003：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:79-88` 仅在页外层提取摘要，结合 `.scratch/e2e_t0277/toast.log` 核对页外大字段组 TOAST 访问为 0，页内正对照为 2800 次。
- AC-0004：TICK-VALID，re_verified。`src/mail_core/db/alembic/versions/20270101_0007_outbox_visible_page.py:10-17` 只建删索引，`src/mail_core/db/baseline.py:17` 指向新版本。核对 `.scratch/e2e_t0277/pg.log` 新建库与 `.scratch/e2e_t0277/restore.log` 跨库恢复、升级、回退、再升级记录，业务快照和附件引用一致，无投递入口。

coverage = 4 / 4

verdict: PASS
