# Gmail 派生投影快照语义与回填修复（t109）

## 背景

t086 将 Gmail `[Gmail]/Important` 与 `[Gmail]/All Mail` 建模为派生视图，但成员关系只做了“命中标签就新增 view location”的只增投影。远端取消 `\Important` 或物理目录删除后，残留的 view location 让消息既不删除也不发 `MESSAGE_REMOVED`。旧 UID 的 delta 只抓 flags，正常增量同步无法观察标签移除；parser 又把“未提供”与“明确空列表”都表示为 `()`。同时 Gmail 身份存在多份判定：运行时只查 `imap_host` 子串，`config["host"]` 创建的 Gmail/Workspace 账号会被当作普通 IMAP。回填则在所有目录失败时仍写完成标记，历史错误完成记录没有修复入口。

## 决策

1. **标签快照是视图成员的唯一权威**

    - `RemoteMessageMeta.labels` 采用三态：`None` = 未提供/截断，保留现状；`()` = 完整空快照，清除成员；非空 tuple = 完整快照，替换成员。
    - IMAP metadata FETCH 与 Gmail delta 的旧 UID flag FETCH 都请求 `X-GM-LABELS`，解析失败/截断返回 `None`，不把缺失误判为空。
    - `sync_label_view_memberships` 在 metadata、delta upsert 与 delta flag patch 三条入口统一执行替换，并同步统计与更新通知。

2. **物理容器位置决定消息存活**

    - 新增 `mail/storage/message_lifecycle.py` 统一分类剩余位置：至少一个 `kind="container"` 位置则保留消息；否则删除全部残留 view 位置、消息并发出 `MESSAGE_REMOVED`。
    - delta delete 与 reconcile delete 共用该语义；reconcile 在最后一批评测账号内 view-only 消息，清理升级前没有新 delete 事件的遗留记录。

3. **Gmail 身份单一边界**

    - `is_gmail_account` 只按邮箱域名或精确 IMAP host 白名单判定，配置 host 与 provider 工厂一致（`imap_host` 优先，其次 `host`），禁止 `gmail` 子串。
    - 历史迁移 0004/0007 冻结；新增 `20261130_0011` 仅处理被旧谓词漏判的 host-only Gmail 账号，转换聚合目录、修正 `[Gmail]` 命名空间，并显式清理这些目录的 checkpoint、瞬态队列、patrol 状态、folder stats 与成员位置；只存在于被转换目录的消息删除，物理容器状态保持。

4. **回填完成由实际结果和算法版本派生**

    - `accounts.label_backfill_version` 与 `label_backfill_completed_at` 共同表达完成；版本缺失或过期即未完成。
    - 仅所有目标目录成功才写入时间戳与当前版本；任一目录失败返回 `failed`、不写完成状态，默认 CLI 重跑全部目录。重放幂等，不产生重复 `message_locations`。
    - 历史完成时间戳保留用于审计，不用破坏性清空掩盖旧错误标记。

## 后果

- 正常增量同步即可收敛 `\Important` 移除；不再依赖一次性 metadata 快照或人工清库。
- 删除路径与 reconcile 对 Important/All Mail 的可见性、统计和通知保持一致。
- host-only Gmail/Workspace 账号升级后使用 view/container 语义；已存在的物理目录 checkpoint、队列、位置与统计不被迁移破坏。
- 旧版本完成记录的账号会重新进入回填；受 lease 与分批拉取约束，运维需关注首次升级后的请求量。
