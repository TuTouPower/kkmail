# Task review t0274（reviewer_focus: 代码）

- task：`t0274_message_url_restore`
- spec：`docs/tasks/t0274_message_url_restore/task.md`
- diff_anchor：`563c314a9cbed28a05e98d8e8d51fc815d7f3e5d`
- target：`git diff 563c314a9cbed28a05e98d8e8d51fc815d7f3e5d`
- round：1
- reviewed_at：2027-01-01T00:43:43+08:00

reviewed_scope: 89feaa01638e8e6f

## Findings

无。

## 结论

- 本轮新发现：0 条。
- 未进表的提示：`tests/e2e/full_stack.spec.ts` 1029 行，本轮新增 9 行。手算 `src/frontend/src/components/message_tools.tsx:25` 的 locate 约 CC 10，既有 MessageReader 和 MessageList 渲染分支较多，新增删除判断位于独立回调。长期约定 `docs/blueprint/conventions.md:130` 仍适用，地址同步及清理细节由本轮更新的两份规格补充。
- 总体判断：已检查安全、正确性、公开契约、资源释放、职责划分、错误反馈及规格一致性，未发现阻断项。无新接口或数据库写入。已核对 `.scratch/e2e_t0274/nav.log` 3 例及 `.scratch/e2e_t0274/full.log` 17 例成功记录。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:16-46` 将选中标识同步至地址，刷新后独立定位并设置原信，`src/frontend/src/components/MessageReader.tsx:84-88` 按标识取详情。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:522-535`、`:590` 区分菜单锚点与打开动作，`src/frontend/src/components/verification_codes.tsx:41` 更新同一选中标识，勾选不改目标。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:7-9`、`:21`、`:88` 共用地址生成逻辑，`src/mail_core/api/mail.py:701-707` 按 UUID 返回账号及原信，不依赖列表。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/App.tsx:174-201` 登录后才加载定位器，`src/frontend/src/components/message_tools.tsx:30-48` 先清空旧信，再校验 UUID、请求本站并对无效与不可用目标提示。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:17-21`、`:42-48` 取消旧请求并复核片段，恢复仅执行读取与本地选择，绕过主动标已读操作。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:204-221` 和 `src/frontend/src/components/use_selection.ts:17-20` 仅清除成功删除的当前邮件，`src/frontend/src/store/mailStore.ts:122-124` 清空时返回列表并触发地址清理。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:523-533` 右键只定位菜单，`:266-270` 与 `src/frontend/src/components/MessageReader.tsx:204-213` 核对当前标识后才处理回执。

coverage = 7 / 7

verdict: PASS

## Round 2 (2027-01-01T11:19:01+08:00)

reviewed_scope: 0b6caaf0ced37e59

### Findings

无。

### 结论

- 前轮代码轴无 finding。测试轴 t0274_test_f0001 已修复，`tests/e2e/mail_writes.ts:6-7` 按 pathname 判断发送请求，登录恢复与直接刷新复用此观察器。核对 `.scratch/e2e_t0274/nav.log` 4 例与 `.scratch/e2e_t0274/full.log` 17 例通过。
- 新发现 0 条。已复核正确性、安全、接口、性能与资源、架构、错误处理及文档，未发现行为偏差。无系统性 follow-up。
- 规模提示：`tests/e2e/full_stack.spec.ts` 1032 行，净增 12 行。`src/frontend/src/components/message_tools.tsx:25` 定位回调手算 CC 约 10，既有列表及阅读器渲染分支仍较多，本轮修复只调整观察器与验证路径。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:16-46` 跟随当前选中项替换片段，恢复原信后由 `src/frontend/src/components/MessageReader.tsx:84-88` 按原信标识读取正文。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:522-535`、`:590` 和 `src/frontend/src/components/verification_codes.tsx:41` 共用阅读选择，菜单锚点和勾选独立。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:7-9`、`:21`、`:88` 共用地址生成，`src/mail_core/api/mail.py:701-707` 独立查询邮件和账号，恢复不删除片段。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/App.tsx:173-201` 先登录再挂载定位器，`src/frontend/src/components/message_tools.tsx:30-48` 清空原信、校验 UUID、只请求本站并提示错误。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:16-21`、`:41-48` 在选择改变时终止旧定位，检查片段后才应用结果，恢复不调用写操作。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:204-221`、`src/frontend/src/components/use_selection.ts:17-20` 核实删除成功才清空当前项，`src/frontend/src/store/mailStore.ts:122-124` 清空时返回列表。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:523-533` 右键只设置菜单，`:266-270` 和 `src/frontend/src/components/MessageReader.tsx:204-213` 根据当前目标处理迟到回执。

coverage = 7 / 7

verdict: PASS
