# Task spec

## 背景

- 现象：`GET /api/outgoing/{uid}` 对 `history=true` 历史回执行返回的 `draft` 被 `Draft` 模型裁剪为空默认值，丢失回执 `content` 中的 `sender/sender_id/subject` 等字段。
- 影响：历史回执行的详情响应契约失真；前端当前不调用该行详情，但公开 API 与生成类型不正确。
- 根因：t0270 新增 `OutgoingDetail.draft: Draft` 响应模型，历史行 `content` 不含 draft 字段，Pydantic 丢弃额外字段。
- 测试缺口：需补历史回执行详情接口返回完整回执字段的测试。
- 线索：t0270 Round 2 review t0270_gen_f0010。
