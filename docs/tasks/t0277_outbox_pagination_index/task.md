# Task spec

## 背景

- 来源：t0270_gen_f0006。
- 内容：`outgoing_messages` 目前无 `(updated_at, id)` 与 `state` 索引，发件箱轮询的 keyset 排序分页历史变大后会全表排序；需按当前外离子查询结构用 EXPLAIN 验证是否只对命中行解压 JSONB，并评估补排序/状态索引（涉及迁移，单独 task）。
