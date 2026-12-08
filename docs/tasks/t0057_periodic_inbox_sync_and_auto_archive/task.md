# Task spec

## 背景

当前系统缺乏独立的全局定时轮询调度器，依赖 `sync_folder_delta` 成功退出时尾递归调度下一轮自身任务（30 秒自调度）。当遭遇偶发网络超时、服务商 429 限流、Worker 重启或重试耗尽时，该自调度链条永久中断，导致系统陷入静默，必须依赖用户手动点击或切换目录才能重新触发同步。
此外，当前增量拉取（`sync_folder_delta`）在拉取到新邮件元数据并存入 `messages` 表后，未连带触发正文归档任务（`ARCHIVE_MIME_BATCH`），导致新邮件的正文内容为空（状态停留在 `METADATA_SYNCED`），用户在未点击阅读前数据库 `message_bodies` 表无正文数据。
多账号场景下（如 300 个邮箱），高频同时发起检查极易触发邮件服务商（如 Outlook/Gmail）的 IP 级限流封禁。系统需要建立 20 分钟（1200 秒）周期的独立 Worker 错峰巡检调度，并实现增量收信连带正文自动存库。

## 契约区

### 范围

- 在 Worker 主循环中增加独立周期巡检调度器，基于配置周期（默认 20 分钟 / 1200 秒）巡检所有启用账号的收件箱（`role = "inbox"`），超时未同步且无在途任务时自动入队 `SYNC_FOLDER_DELTA`。
- 多账号收件箱检查任务入队时执行错峰打散（Stagger），将任务的 `run_after` 均匀分散在轮询周期内，避免瞬时并发冲击。
- 移除 `sync_folder_delta` 执行完毕后的尾递归自调度代码，实现调度与执行解耦。
- 在 `sync_folder_delta` 发现新邮件入库（`upserted > 0`）时，自动在同事务中入队 `ARCHIVE_MIME_BATCH` 正文归档任务。
- 支持环境变量 `MAIL_CORE_INBOX_POLL_INTERVAL_S` 配置轮询周期（默认 1200 秒）。
- 更新相关配置契约文件与文档。

### 非范围

- 不修改非收件箱文件夹（如垃圾箱、草稿箱、自定义目录）的自动定期扫描（仍由用户导航按需触发）。
- 不引入前端定时轮询器（保持调度权 100% 归属于后端 Worker，前端仅通过 SSE 被动更新）。
- 不调整既有 8 个全局并发外联连接槽位约束。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-0001：Worker 主循环定期执行收件箱巡检调度，对所有启用（`sync_enabled=true`）账号的有效收件箱（`role="inbox"` 且非 paused），当距上次检查超期（默认 1200 秒）且无在途任务时，自动入队 `SYNC_FOLDER_DELTA` 任务。
- [ ] AC-0002：批量入队多账号收件箱检查任务时，执行错峰平摊，各任务的 `run_after` 时间在周期窗口内均匀分散，避免瞬时并发堆积。
- [ ] AC-0003：移除 `sync_folder_delta` 退出时的尾递归自调度逻辑，单次任务执行完毕后不再自我追加下一轮任务。
- [ ] AC-0004：`sync_folder_delta` 检测到新拉取邮件（`upserted > 0`）时，自动入队 `ARCHIVE_MIME_BATCH` 正文归档任务。
- [ ] AC-0005：Worker 消费自动触发的 `ARCHIVE_MIME_BATCH` 任务后，对应邮件的 HTML/纯文本正文成功解析并持久化写入 PostgreSQL `message_bodies` 表。
- [ ] AC-0006：单次增量检查遭遇异常失败或重试耗尽后，下一个周期的 Worker 巡检调度仍能正常为该账号收件箱补发任务，具备自愈能力。
- [ ] AC-0007：环境变量 `MAIL_CORE_INBOX_POLL_INTERVAL_S` 支持动态覆盖收件箱轮询周期，未配置时默认 1200.0 秒。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

全部 AC 可自动测试。

## 上下文区

- 来源：用户需求与架构排查

### 有意不测

- 真实外部 300 个真实 Outlook 邮箱的长周期在线运行（使用本地 DB 夹具与 mock provider 模拟大账号集与时间推移）。

### 测试策略

- 单元测试：`tests/mail_core/test_worker_scheduler.py` 验证巡检调度逻辑、超时判定、任务去重、错峰打散时间计算以及失败自愈。
- 集成测试：`tests/mail_core/test_delta_archive_integration.py` 验证增量收信拉到新邮件后，自动派生 `ARCHIVE_MIME_BATCH` 并解析落库 `message_bodies`。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

无

### 风险与回退

- 风险：若数据库中积压了大量长期未同步的冷账号，初次巡检可能一次性排队较多任务。
- 防御：错峰打散算法将任务在 1200 秒内平摊，且受既有全局 8 连接槽位限制，不会冲击外部提供商或打满线程。
- 回退：git revert 对应 commit。

### 依赖与约束

- 依赖既有 `worker_jobs` 表结构与 `ConnectionSlots` 机制，无需新增数据库迁移。

### Finalization 时更新的 blueprint

- `docs/blueprint/architecture.md`：记录 20 分钟独立收件箱巡检调度器、错峰平摊策略及增量收信连带正文自动存库架构。
