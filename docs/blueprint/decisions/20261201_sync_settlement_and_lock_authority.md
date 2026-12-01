# 同步写路径结算、锁序与 full-scan 状态机收口（t108）

## 背景

同步写路径存在三个同源权威分裂：批量推送异常覆盖逐项结果；请求目标与 job link 的锁序在不同入口不一致；无 HTTP/应用入口的 `mode="full"` 请求仍保留 `requested_generation` / `scan_generation` 状态机。另有 `sync:` / `sync-folders:` 两套文件夹发现键，以及收尾写库异常时账户 lease 泄漏到 TTL。

## 决策

1. **逐项结算与三态**：远程推送以 provider 每个 item 的返回结果为准落库；批量异常把当批剩余 move/trash 记为“已发出但结果未知”，保持 IN_PROGRESS 并写入 `remote_outcome_unknown` 标记，等待对账，回收器不得盲目重放；幂等 flag 写与后续未执行分片分别走安全重试/延迟 defer。容量异常视为派发前控制失败，未执行项 defer，已完成结果不重排。fencing 丢失立即停止发送，过期执行者不回写。
2. **Target→Link 单一锁原语**：`lock_request_target_sets` 锁定受影响请求的完整 target 集（UUID 升序），所有结算/回收/收敛入口先 target 后 link；waiting-only target 在 `migrate_waiting_links` 首条 UPDATE 前锁定。
3. **删除不可达 full-scan**：生产入口只产生 delta/文件夹发现请求；删除 `mode="full"` 创建路径、`SyncRequestTarget.requested_generation`、`SyncCheckpoint.scan_generation` 与代际校验。初次基线、游标失效重建、`full_scan_complete` 与“耗尽后才 reconcile”保留。迁移 `20261201_0012` 将历史 full 请求收敛为 delta、剥离活跃 job payload 的 `full`/`scan_generation`、保留 checkpoint 游标与基线状态；downgrade 恢复两列并重新生成 target 代际，checkpoint 代际置 NULL。
4. **统一发现键与租约释放**：四类文件夹发现入口统一 `sync:{account_id}`，迁移合并存量 `sync-folders:` 活跃 job；`lease_busy` 带 followup 且不消耗失败预算。`sync_account_folders` / `sync_folder_metadata` 收尾写库异常时，在独立事务释放当前 lease 后原样抛出；cleanup 失败只告警，旧 lease 所有者无法释放新 lease。

## 取舍

- 未知 move/trash 不立即收敛为 FAILED/PENDING：重放会把已成功移动误判为 UID missing，本地位置与服务器分叉。对账由 `reconcile_unknown_remote_operations` 在推送租约内、宽限期后按本地权威同步状态消费：已反映为 DONE，宽限期后未变化才安全转 PENDING。
- 幂等 flag 未知结果允许安全重试，避免账号状态长期停滞；这不违反“未知副作用不盲目重放”，因为重复应用同一 flag 值与一次执行等价。
- 历史 full 请求不再保留 `full` 语义；需要完整重扫时走游标失效重建路径，而不是新的 full 请求类型。
- downgrade 不重建被删除的 historical full 拼写与 job payload 键；恢复后的旧运行时以新的 full 请求/自愈重建路径继续工作，已持久化业务行不丢失。
