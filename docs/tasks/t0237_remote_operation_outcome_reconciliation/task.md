# Task spec

## 背景

- 来源：t108 遗留。

- 内容：t108 把批量推送中“已发出但结果未知”的 move/trash 保持为 `in_progress` 并写入 `remote_outcome_unknown` 标记，回收器不再盲目重放；`reconcile_unknown_remote_operations` 在推送租约内、宽限期后按本地权威同步状态消费这些行：目标已反映则 `done`，宽限期后本地源状态未变则安全回 `pending` 重试。剩余增强（直接向 provider 查询远端 UID/COPYUID 以缩短本地状态依赖）如需要可另立条目；flag 类未知结果按幂等重试处理，不在本条目范围。

- 迁移来源：原 p119
