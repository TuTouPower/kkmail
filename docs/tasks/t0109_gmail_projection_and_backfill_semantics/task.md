# Task spec

## 背景

t086 把 Gmail 虚拟标签改为派生视图，但成员关系被建模成只增缓存：`upsert_messages` 只在 `meta.labels` 命中时新增 view `MessageLocation`，远端移除 `\Important` 后本地仍保留；物理目录 delete delta 删掉物理位置后，残留 view location 让 `remaining is not None`，消息既不删除也不发 `MESSAGE_REMOVED`，Important 视图长期保留已不存在或已取消标签的邮件。IMAP delta 对旧 UID 只抓 flags，新 UID 才 fetch metadata page，正常增量同步无法及时重读旧邮件的 `X-GM-LABELS`；parser/DTO 又把“标签未提供”和“明确空列表”都表示为 `()`，无法区分保留与清空。t086 review 已把该生命周期列为范围外观察，合并态仍未闭环。

同时存在两个身份真相：`validate_connection` 与 provider 工厂接受 `config["host"]`，但 `is_gmail_account` 与迁移 0004/0007 只查 `imap_host`，且用 host 子串包含 `gmail` 判定，可能误判 `notgmail.example.com`。用 `host` 创建的 Gmail/Workspace 账号会被当作非 Gmail，`[Gmail]/All Mail` 以 container 全量同步造成重复拉取，标签视图与回填全部跳过。标签回填又在所有目录都失败时仍写 `label_backfill_completed_at` 并返回 `completed`，账号默认永久跳过；历史已有错误完成标记的账号没有修复路径。部分完成后重跑策略也未定义。

根因是派生投影没有“完整标签快照替换”语义、Gmail 身份判定有多份实现、回填完成标记是布尔值而不是带版本的逐目录工作状态。按开发铁律，把标签快照设为唯一权威，补旧 UID 标签采集入口，统一账号身份 helper，并让完成状态由实际工作结果和算法版本派生；旧版本完成记录视为未完成，重跑幂等。

## 契约区

### 范围

- 标签快照替换：metadata 页与 Gmail delta 的旧 UID 标签更新都产出可区分三态的标签快照：未提供/截断（保留现状）、明确空列表（清除 view 成员）、包含标签（替换成员）。删除快照中不存在的 view `MessageLocation`，保持统计与更新通知一致。
- 旧 UID 采集：Gmail 账号的 delta flag 变化对需要重读标签的旧 UID 拉取 `X-GM-LABELS`（受控批量、可失败重试），使正常增量同步也能收敛标签移除，而不是只依赖一次人为 metadata 快照。
- 删除与 reconcile：物理目录 delete 后若消息只剩 view location，清理 view-only 成员并按无物理位置删除消息、发 `MESSAGE_REMOVED`；仍有另一物理位置时必须保留消息；reconcile 对升级前已存在、没有新 delete 事件的 view-only 记录也执行清理。
- Gmail 身份单一实现：提取共享 `is_gmail_account`，按邮箱域名或精确 host 白名单（`imap.gmail.com`、`imap.googlemail.com` 等）判定，禁止 `gmail` 子串误判；运行时与新增迁移共用边界；历史迁移保持冻结，不重写 0004/0007；新增迁移把仅配置 `host` 的现有 Gmail 账号目录修正为 view/container 语义，并明确 checkpoint、队列、已有位置/统计的处置。
- 回填完成语义：仅当所有目标目录成功时写完成标记；完成状态带算法版本（或等价的可验证逐目录状态），旧版本记录视为未完成并参与默认重跑，不依赖破坏性清空历史标记；存在失败目录时返回 failed/未完成态并保留可续跑信息；部分完成重跑允许幂等重放全部目录，但不得产生重复成员；如追求省流量，可跳过已成功目录，但必须持久化逐目录状态。

### 非范围

- Gmail push/IDLE 协议行为。
- All Mail 视图的查询派生算法本身（仅保证删除正确）。
- 远程 IMAP 标签回填的并发调度优化。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：正常增量同步（不仅是一次完整 metadata 快照）中，Gmail 旧 UID 的 `\Important` 标签移除后，Important 视图列表与统计不再包含该邮件；标签未提供/截断时保留现状，明确空列表时清除，包含标签时保持/替换成员；三态均有协议 stub 到生产入口的验证，更新通知与统计同步收敛。
- [x] AC-0002：邮件从最后一个物理目录删除后，即使仍存在 view location，本地消息被删除并发 `MESSAGE_REMOVED`；仍有另一物理位置时消息保留且视图成员按标签快照更新；reconcile 清理升级前已存在、没有新 delete 事件的 view-only 记录；Important/All Mail 不再返回该邮件。
- [x] AC-0003：仅配置 `config["host"]="imap.gmail.com"`（无 `imap_host`）的 Gmail/Workspace 账号被识别为 Gmail；`notgmail.example.com` 等非 Gmail 负例不被误判；运行时与新增迁移使用同一域名/精确 host 边界；已有账号经迁移后目录为 view/container 语义，checkpoint、队列、已有位置/统计保持可用；历史迁移不重写。
- [x] AC-0004：标签回填在任一目录失败时不写完成标记，返回未完成/失败状态，默认重跑继续处理；全部目录成功后才写带算法版本的完成状态；旧版本/历史错误的 Gmail 完成记录在升级后被判定为未完成并参与默认重跑，不依赖破坏性清空，也不会继续被默认跳过。
- [x] AC-0005：回填部分完成后重跑幂等：允许重放全部目录或跳过已成功目录，但不得产生重复 `message_locations` 或重复拉取无关邮件；若选择跳过，必须持久化逐目录完成状态并在重跑后仍能补齐失败目录。
- [x] AC-0006：后端完整 PG 套件与项目门禁全量通过；门禁命令与取证口径按 `docs/blueprint/testing.md` 与本 task 测试策略执行。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。使用 PG 集成测试、IMAP stub 与迁移夹具；真实 Gmail 账号的回填耗时与配额仍作为部署后运维验证，不纳入 AC。

## 上下文区

- 关联 spec：docs/specs/mail_sync_and_storage.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；t086 review 已记录 Important 成员只增不减为范围外观察，t088/t092 合并后仍未闭环；已核对 `metadata.py:156-166`、`reconcile.py:68-89`、`label_backfill.py:161-166`、`folder_views.py:48`。Codex 审阅 109-01..109-04 已纳入本规格（见 progress.md）。

### 有意不测

- 真实 Gmail 服务器标签变更的端到端时延：用 IMAP stub 与 PG 集成覆盖成员关系。
- 历史邮件全量回填的配额与耗时：作为部署后运维动作。
- 历史 0004/0007 迁移的重放：迁移冻结，由新增迁移与运行时 helper 承担新语义。

### 测试策略

- 门禁口径：后端 full PG 用 `scripts/run-mail-core-tests.sh run`；模板/前端/桌面/敏感扫描用 `docs/blueprint/testing.md` 的 `test_cmd`；黑盒用 `blackbox_verify`。未执行项必须在 `progress.md` 记录命令、跳过原因与替代证据。
- 新增标签三态、旧 UID delta 采集、view-only 清理、另一物理位置保留、host-only Gmail 识别与迁移、非 Gmail 负例、全失败回填续跑、历史错误标记修复、部分完成重跑幂等用例。
- 扩展现有 `test_gmail_label_views.py`、`test_gmail_label_backfill.py`、`test_t092_orthogonal_folder_lifecycle.py`。
- 全量 PG 门禁。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。Gmail `X-GM-LABELS`、IMAP delta 与现有派生视图契约已核实；新增的旧 UID 标签批量读取策略由 IMAP stub 验收。

### 风险与回退

- 风险：旧 UID 标签重读增加 IMAP 请求量；删除 view location 可能误删刚到达邮件的成员；host-only 迁移可能影响非 Gmail 自定义 IMAP 账号；旧版本完成记录会让存量账号重新进入回填，需控制批次与 lease。
- 回退：撤回实现 commit；迁移提供 downgrade；回填标记恢复原语义并保留失败明细；旧 UID 标签重读关闭后恢复仅 metadata 快照更新。

### 依赖与约束

- 依赖 t086/t088/t092 的派生视图、回填与目录状态模型；与 t108 冲突（迁移头与同步写路径）。
- 依赖 t110 作为共享 full PG 基线（翻译 API 测试签名修复）。
- 约束：标签快照必须来自完整/明确截断的协议响应；不得用“当前视图名称”猜测成员关系；历史迁移不重写，运行时与新增迁移共用同一 Gmail 判定边界。

### Finalization 时更新的 blueprint

- `docs/blueprint/domain.md`：派生视图成员是标签快照投影，不是只增缓存；旧 UID 标签重读属于正常增量契约。
- `docs/blueprint/decisions/YYYYMMDD_gmail_projection_snapshot_semantics.md`：标签快照替换、view-only 清理与历史回填修复决策。
- `docs/blueprint/conventions.md`：Gmail 身份判定单一 helper（精确 host/域名）与回填完成状态规则。
