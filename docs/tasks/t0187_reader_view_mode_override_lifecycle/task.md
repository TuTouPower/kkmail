# Task spec

## 背景

- 来源：t066 创建前审阅（Codex）承接原 p066 同类位点；`src/frontend/src/components/MessageReader.tsx:82`

- 内容：`viewModeOverride` 当前为单个 `{ key, mode }` 组件局部 state，只保留最后操作的邮件；切换邮件后原邮件的“原样/深色”覆盖丢失或被覆盖，刷新页面也会丢失。需先确认产品语义：单信覆盖应仅当前会话、按邮件分别保留，还是像正文深色偏好一样持久化；随后改为按邮件 ID 管理的状态并补测多邮件切换、unmount/remount 与刷新行为。t066 仅处理远程图片放行，不扩大范围，故未一并实施。

- 迁移来源：原 p068
