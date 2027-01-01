# Task review t0274（reviewer_focus: 测试）

- task：`t0274_message_url_restore`
- spec：`docs/tasks/t0274_message_url_restore/task.md`
- diff_anchor：`563c314a9cbed28a05e98d8e8d51fc815d7f3e5d`
- target：`git diff 563c314a9cbed28a05e98d8e8d51fc815d7f3e5d`
- round：1
- reviewed_at：2027-01-01T00:43:41+08:00

reviewed_scope: 89feaa01638e8e6f

## Findings

### t0274_test_f0001 - 零写请求断言漏掉真实发送请求

- 严重度：important
- 锚点：AC-0005，恢复邮件不能额外发送。
- 位置：`tests/e2e/message_navigation.spec.ts:21`、`tests/e2e/message_navigation.spec.ts:77`、`src/frontend/src/components/composer.tsx:300`
- 问题：监听器对完整请求 URL 做末尾匹配，生产发送使用 POST `/send?revision=...`。即使刷新期间实际发出该请求，记录仍为空，零发送断言必然漏报。
- 建议：用 `new URL(req.url()).pathname` 匹配写路径，核对含 revision 的生产发送地址可被捕获；在登录恢复场景复用该监听。

## 结论

- 改测方向复核：无。既有断言保留，补充了导航及并发行为。未发现跳过、删除、阈值放宽、用赋值替代交互或模拟被测逻辑。
- 本轮新发现：1 条
- 未进表的提示：无
- 总体判断：实查 `.scratch/e2e_t0274/nav.log` 3 例和 `.scratch/e2e_t0274/full.log` 17 例通过，真实登录与恢复证据成立，零发送断言仍有假绿。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:33` 切换后刷新，核对 URL、标题和 iframe 正文。
- AC-0002：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:33` 实操多选、菜单、键盘、搜索和验证码入口。
- AC-0003：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:67` 空列表跨账号两次刷新，`tests/e2e/full_stack.spec.ts:824` 核对剪贴板与地址。
- AC-0004：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:824` 隔离浏览器登录后直达，`message_tools.test.tsx:95` 和浏览器 404 场景核对非法链接、错误和清空旧信。
- AC-0005：TICK-VOID，re_verified。`message_tools.test.tsx:76` 覆盖迟到成功与失败，但 `tests/e2e/message_navigation.spec.ts:21` 无法捕获真实发送路径。
- AC-0006：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:824` 手机返回后刷新，`tests/e2e/message_navigation.spec.ts:83` 验证删除失败和成功后阅读状态。
- AC-0007：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:33` 和第 83 行核对右键取消不读、打开切换、旧删除回执及新目标。

coverage = 7 / 7

verdict: FAIL

## Round 2 (2027-01-01T11:18:47+08:00)

reviewed_scope: 0b6caaf0ced37e59

### 结论

- 前轮 finding 复核：t0274_test_f0001 已消除。生产发送使用 POST 并携带 revision，`tests/e2e/mail_writes.ts:6` 取 pathname 匹配，`tests/e2e/message_navigation.spec.ts:111` 通过浏览器发出带查询参数的隔离请求，精确断言捕获路径。登录前已安装同一监听。
- 改测方向复核：无迁就实现。复核未发现删改旧预期、恒真、跳过、放宽阈值或模拟被测逻辑。新增请求只用于验证监听能力，真实登录、复制和刷新仍由浏览器执行。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：核实 `.scratch/e2e_t0274/nav.log` 4 例和 `.scratch/e2e_t0274/full.log` 17 例通过，后者有真实 FastAPI、Worker 和隔离数据库运行记录，包含手机登录恢复。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:31` 切信与刷新均断言地址、标题及 iframe 正文。
- AC-0002：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:31` 检查勾选、菜单、键盘、搜索和验证码打开后的目标。
- AC-0003：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:65` 空列表跨账号连续刷新两次，`tests/e2e/full_stack.spec.ts:825` 核对复制与当前地址一致。
- AC-0004：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:854` 独立上下文登录恢复，`message_tools.test.tsx:95` 与浏览器缺失目标场景核对错误提示和旧信清除。
- AC-0005：TICK-VALID，re_verified。`message_tools.test.tsx:76` 延迟成功及失败均不能覆盖新选择，`tests/e2e/full_stack.spec.ts:860` 与定向跨账号测试均断言恢复期间读、旗标及发送请求为空。
- AC-0006：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:871` 返回列表再刷新，`tests/e2e/message_navigation.spec.ts:81` 删除失败保留原信、成功清除地址并刷新。
- AC-0007：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:31` 和第 81 行分别检查右键取消不标读、显式打开及迟到删除回执。

coverage = 7 / 7

verdict: PASS
