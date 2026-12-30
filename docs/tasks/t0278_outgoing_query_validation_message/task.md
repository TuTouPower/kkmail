# Task spec

## 背景

- 来源：t0270_gen_f0005。
- 内容：发件箱列表的非法分页参数（`state`、`limit`、`exclude_draft` 与游标）经全局 RequestValidationError handler 返回草稿保存文案「请检查草稿字段及附件大小」，误导且与 OpenAPI 422 结构不一致；需按路由区分查询参数与请求体校验文案或统一错误结构。
