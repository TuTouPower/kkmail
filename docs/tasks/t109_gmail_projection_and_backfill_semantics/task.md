# Task spec

## 背景

t086 把 Gmail 虚拟标签改为派生视图，但成员关系被建模成只增缓存：`upsert_messages` 只在 `meta.labels` 命中时新增 view `MessageLocation`，远端移除 `\Important` 后本地仍保留；物理目录 delete delta 删掉物理位置后，残留 view location 让 `remaining is not None`，消息既不删除也不发 `MESSAGE_REMOVED`，Important 视图长期保留已不存在或已取消标签的邮件。t086 review 已把该生命周期列为范围外观察，合并态仍未闭环。

同时存在两个身份真相：`validate_connection` 与 provider 工厂接受 `config["host"]`，但 `is_gmail_account` 与迁移 0004/0007 只查 `imap_host`；用 `host` 创建的 Gmail/Workspace 账号会被当作非 Gmail，`[Gmail]/All Mail` 以 container 全量同步造成重复拉取，标签视图与回填全部跳过。标签回填又在所有目录都失败时仍写 `label_backfill_completed_at` 并返回 `completed`，账号默认永久跳过，与 t088 AC-007 的失败可续语义冲突。

根因是派生投影没有“完整标签快照替换”语义、Gmail 身份判定有多份实现、回填完成标记是布尔值而不是逐目录工作状态。按开发铁律，把标签快照设为唯一权威，统一账号身份 helper，并让完成状态由实际工作结果派生。

## 契约区

### 范围

- 标签快照替换：metadata 页拿到完整 `X-GM-LABELS` 时，删除该消息在该快照中不存在的 view `MessageLocation`；必须区分“标签字段未提供”与“标签为空”。
- 删除与 reconcile：物理目录 delete 后若消息只剩 view location，清理 view-only 成员并按无物理位置删除消息、发 `MESSAGE_REMOVED`；reconcile 不得因 view location 保留无物理目录的 Message。
- Gmail 身份单一实现：提取共享 `is_gmail_account`，同时接受邮箱域名与 `config["imap_host"] or config["host"]`；运行时与迁移共用同一判定；新增迁移把仅配置 `host` 的现有 Gmail 账号目录修正为 view/container 语义。
- 回填完成语义：仅当所有目标目录成功时写完成标记；存在失败目录时返回 failed/未完成态并保留可续跑信息，重跑只处理未完成目录或安全幂等重放；删除把全失败固化为 completed 的测试。

### 非范围

- Gmail push/IDLE 协议行为。
- All Mail 视图的查询派生算法本身（仅保证删除正确）。
- 远程 IMAP 标签回填的并发调度优化。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：一封已在 Important 视图的邮件，经一次标签快照不再包含 `\Important` 的 metadata 同步后，Important 视图列表与统计不再包含该邮件；普通目录中的该邮件不受影响。
- [ ] AC-002：邮件从最后一个物理目录删除后，即使仍存在 view location，本地消息被删除并发 `MESSAGE_REMOVED`；Important/All Mail 不再返回该邮件；reconcile 对 view-only 消息执行同一清理。
- [ ] AC-003：仅配置 `config["host"]="imap.gmail.com"`（无 `imap_host`）的 Gmail/Workspace 账号被识别为 Gmail：`[Gmail]/All Mail`、`[Gmail]/Important` 为只读 view，不进入全量同步队列；已有账号经迁移后同样成立。
- [ ] AC-004：标签回填在任一目录失败时不写 `label_backfill_completed_at`，返回未完成/失败状态，默认重跑继续处理；全部目录成功后才写完成标记。
- [ ] AC-005：回填部分完成后重跑不产生重复 `message_locations`，已完成目录不重复拉取或产生重复成员。
- [ ] AC-006：后端完整 PG 套件与项目门禁全量通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。使用 PG 集成测试与 IMAP stub；真实 Gmail 账号的回填耗时仍作为部署后运维验证，不纳入 AC。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；t086 review 已记录 Important 成员只增不减为范围外观察，t088/t092 合并后仍未闭环；已核对 `metadata.py:156-166`、`reconcile.py:68-89`、`label_backfill.py:161-166`、`folder_views.py:48`。

### 有意不测

- 真实 Gmail 服务器标签变更的端到端时延：用 IMAP stub 与 PG 集成覆盖成员关系。
- 历史邮件全量回填的配额与耗时：作为部署后运维动作。

### 测试策略

- 新增标签移除、view-only 物理删除、reconcile 清理、host-only Gmail 识别与迁移、全失败回填续跑用例。
- 扩展现有 `test_gmail_label_views.py`、`test_gmail_label_backfill.py`、`test_t092_orthogonal_folder_lifecycle.py`。
- 全量 PG 门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。Gmail `X-GM-LABELS` 与现有派生视图契约已核实。

### 风险与回退

- 风险：删除 view location 可能误删刚到达邮件的成员；host-only 迁移可能影响非 Gmail 自定义 IMAP 账号；回填完成标记收紧会让历史账号重新进入回填。
- 回退：撤回实现 commit；迁移提供 downgrade；回填标记恢复原语义并保留失败明细。

### 依赖与约束

- 依赖 t086/t088/t092 的派生视图、回填与目录状态模型。
- 约束：标签快照必须来自完整 metadata 页；不得用“当前视图名称”猜测成员关系；迁移与运行时共用同一 Gmail 判定。

### Finalization 时更新的 blueprint

- `docs/blueprint/domain.md`：派生视图成员是标签快照投影，不是只增缓存。
- `docs/blueprint/decisions/YYYYMMDD_gmail_projection_snapshot_semantics.md`：标签快照替换与 view-only 清理决策。
- `docs/blueprint/conventions.md`：Gmail 身份判定单一 helper 与回填完成状态规则。
