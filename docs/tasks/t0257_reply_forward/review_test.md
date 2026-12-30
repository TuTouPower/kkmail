# Task review t0257（reviewer_focus: 测试）

- task：`t0257_reply_forward`
- spec：`docs/tasks/t0257_reply_forward/task.md`
- diff_anchor：`ca7e49a93ba00e6a13dab4e5b525b0a444b63503`
- target：`git diff ca7e49a93ba00e6a13dab4e5b525b0a444b63503`
- round：1
- reviewed_at：2026-12-30T12:26:10+08:00

reviewed_scope: 99987a8c18d100e3

## Findings

### t0257_test_f0001 - 会话切换以空选择验证单封操作目标

- 严重度：important
- 锚点：AC-0007
- 位置：`src/frontend/src/components/correspondence.test.tsx:34-45`、`tests/e2e/full_stack.spec.ts:718-733`
- 问题：组件测试只传入邮件 ID，未设置当前选择，比较切换前后两个 null。即使进入会话就清空选择，该断言仍通过。全栈测试退出会话才回复，仅校验通用主题前缀、引用标记和保存提示。若切换时误选另一封且回复另一封，以上断言仍可通过。既有阅读器单封操作测试未进入会话。
- 建议：用可区分的两封关联邮件，选中其中一封，进入会话展开另一封，执行标星并核对两封邮件状态。切回单封、翻页返回后核对账号和搜索结果顺序。

## 结论

- 改测方向复核：无。仅新增测试，未删改既有断言。数据库用例 skipif 受 `tests/mail_core/conftest.py:32` 和专用 PostgreSQL 门禁约束。前端替身限于 HTTP 和确认框。未发现其他危险模式。
- 本轮新发现：1 条
- 未进表的提示：可补充受控收件端解析衍生草稿生成的 MIME、Graph 新同步与已发送副本联合样本。现有测试分别验证报头、附件与归档原文。
- 总体判断：静态复核测试及 `.scratch/e2e_t0257/full_stack.log`，真实 Worker、FastAPI 和 Chromium 共 11 项通过，最后一项覆盖实信切换和保存。AC-0007 选择断言不能证明目标隔离。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 验证回复地址、变更提示和无附件，`test_reply_addresses_and_original_reference` 验证回退。
- AC-0002：TICK-VALID，re_verified。`test_reply_addresses_and_original_reference` 核对去重与本人排除，`correspondence.test.tsx:12-26` 检查主地址提示、取消与确认结果。
- AC-0003：TICK-VALID，re_verified。`full_stack.spec.ts:718` 核对编辑框引用和保存，`test_reply_addresses_and_original_reference` 校验带父标识和无父标识的邮件报头。
- AC-0004：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 比对转发附件字节，`test_private_urls_do_not_leave_the_instance` 检查链接过滤，`correspondence.test.tsx:37-39` 验证取消移除时不生成草稿。
- AC-0005：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 核对关联邮件顺序，`correspondence.test.tsx:40-44` 核对折叠和退出。
- AC-0006：TICK-VALID，re_verified。`test_ambiguous_missing_and_cyclic_headers` 检查歧义、断链、循环，数据库用例排除同主题及其他账号邮件。
- AC-0007：TICK-VOID，re_verified。`correspondence.test.tsx:36-45` 比较空选择，实信测试未核对操作目标，见 t0257_test_f0001。
- AC-0008：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 归档 MIME 后从原文恢复父子关系，`test_ambiguous_missing_and_cyclic_headers` 验证历史缺失时独立显示。

coverage = 8 / 8

verdict: FAIL

## Round 2 (2026-12-30T12:36:13+08:00)

reviewed_scope: c3cdfe6158d38b73

### Findings

### t0257_test_f0002 - 手工回填收件箱缓存替代搜索翻页与返回

- 严重度：important
- 锚点：AC-0007
- 位置：`src/frontend/src/components/MessageReader.test.tsx:670-687`、`src/frontend/src/components/MessageList.tsx:131-160`
- 问题：新用例直接把收件箱缓存换成一封邮件，再写回刚保存的数组并读取顺序。只挂载阅读器，未产生搜索分页请求，也未经过搜索结果合并。即使搜索下一页错误地排在第一页前面，或加载了其他账号的结果，回填仍将恢复测试自身保存的顺序。此处 API 写入替代了 AC 指定的翻页与返回。
- 建议：保留标星目标断言。按 `MessageList.test.tsx:548` 触发搜索与触底加载，结合会话切换和返回，断言可见邮件顺序与账号归属。

### 结论

- 前轮 finding 复核：t0257_test_f0001 已消除。`MessageReader.test.tsx:663-682` 选中 m-1 后点击 m-2 摘要，核对唯一标星请求和唯一标星行均为 m-1。
- 改测方向复核：旧迁移用例因固定三段版本链失效，已整体移除并说明。新用例 `test_reply_link_schema_preserves_outgoing_and_unified_baseline` 核对前驱、单一基线及表集合，既有 `test_outgoing_upgrade_and_safe_downgrade` 保留旧版升级验证。未见迁就输出改测。异常附件用例仅替代存储读和 DB 返回，实际转发筛选仍执行。
- 本轮新发现：1 条
- 未进表的提示：无
- 总体判断：`.scratch/e2e_t0257/final_stack.log` 确认真实 Worker、FastAPI 和 Chromium 11 项通过，第 11 项覆盖会话和回复草稿。新翻页验证绕过搜索路径，阻断通过。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 核对 Reply-To、变更提示及附件排除，地址回退由 `test_reply_addresses_and_original_reference` 验证。
- AC-0002：TICK-VALID，re_verified。`test_reply_addresses_and_original_reference` 检查去重与本人地址排除，`correspondence.test.tsx:12-26` 检查身份提示与取消。
- AC-0003：TICK-VALID，re_verified。`test_quoted_instructions_are_literal` 核对纯文字和 HTML 引用，`test_reply_addresses_and_original_reference` 核对回复报头。
- AC-0004：TICK-VALID，re_verified。`test_partial_missing_and_corrupt_files` 检查损坏及超限名单，归档用例核对转发附件字节，`test_private_urls_do_not_leave_the_instance` 检查私有链接过滤。
- AC-0005：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 检查关联顺序，`MessageReader.test.tsx:674-682` 点击会话摘要后退出会话。
- AC-0006：TICK-VALID，re_verified。`test_duplicate_headers_never_use_fallback` 和 `test_ambiguous_missing_and_cyclic_headers` 验证冲突、断链与循环，归档用例排除跨账号邮件。
- AC-0007：TICK-VOID，re_verified。`MessageReader.test.tsx:683-687` 用收件箱缓存回填替代搜索翻页与返回，见 t0257_test_f0002。
- AC-0008：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 检查新归档关联，`test_legacy_content_id_attachment_and_conversation_backfill` 从旧原文恢复关联字段并刷新回读。

coverage = 8 / 8

verdict: FAIL

## Round 3 (2026-12-30T12:38:38+08:00)

reviewed_scope: b5d4303bb0ecf454

### Findings

无。

### 结论

- 前轮 finding 复核：t0257_test_f0001 已消除，`MessageReader.test.tsx:663-685` 保留唯一请求目标与唯一标星行断言。t0257_test_f0002 已消除，`MessageList.test.tsx:210-248` 联合挂载列表和阅读器，输入搜索词并进入会话，模拟浏览器触底事件，实际请求下一页。第二页时间更新，断言仍按服务端顺序排列。退出会话、选择第二行、返回首行后再次核对顺序，未手工回填缓存。
- 改测方向复核：无迁就实现改测。旧三段迁移测试替换理由与覆盖同上轮。PG 条件执行受专用数据库门禁约束。新增触底回调后必须出现第二页，否则断言失败。未发现新增危险模式。
- 本轮新发现：0 条
- 未进表的提示：搜索分页样本使用同一账号，跨账号隔离另由数据库用例检查。可扩展两账号混合分页样本。
- 总体判断：静态复核通过。`.scratch/e2e_t0257/third_stack.log` 记录真实 FastAPI、Worker 和 Chromium，11 项通过，第 11 项覆盖会话切换与回复草稿保存。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 核对 Reply-To、地址变化和无附件，`test_reply_addresses_and_original_reference` 检查回退。
- AC-0002：TICK-VALID，re_verified。`test_reply_addresses_and_original_reference` 核对去重与本人地址排除，`correspondence.test.tsx:12-26` 验证身份提示、取消与确认。
- AC-0003：TICK-VALID，re_verified。`full_stack.spec.ts:718` 核对可编辑引用和保存，`test_reply_addresses_and_original_reference` 核对有无关联时的报头。
- AC-0004：TICK-VALID，re_verified。`test_partial_missing_and_corrupt_files` 检查损坏与超限名单，归档用例核对附件内容，`test_private_urls_do_not_leave_the_instance` 核对私有链接过滤。
- AC-0005：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 验证同账号关联顺序，`MessageReader.test.tsx:674-685` 操作会话摘要并切回单封。
- AC-0006：TICK-VALID，re_verified。`test_pending_headers_can_only_block_ambiguous_links` 检查未确认标识，`test_ambiguous_missing_and_cyclic_headers` 检查断链与循环，归档用例排除同主题和跨账号邮件。
- AC-0007：TICK-VALID，re_verified。`MessageReader.test.tsx:663-685` 核对仅标星目标邮件，`MessageList.test.tsx:210-248` 验证会话中搜索翻页及返回后顺序和选择。
- AC-0008：TICK-VALID，re_verified。`test_local_conversation_and_reply_draft` 验证新归档关联，`test_legacy_content_id_attachment_and_conversation_backfill` 验证旧原文回填与持久化读取。

coverage = 8 / 8

verdict: PASS
