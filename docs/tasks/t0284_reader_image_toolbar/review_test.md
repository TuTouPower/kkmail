# Task review t0284（reviewer_focus: 测试）

- task：`t0284_reader_image_toolbar`
- spec：`docs/tasks/t0284_reader_image_toolbar/task.md`
- diff_anchor：`fa6c71c09a968135aa8e9c4c6ba329d1c918e903`
- target：`git diff fa6c71c09a968135aa8e9c4c6ba329d1c918e903`
- round：1
- reviewed_at：2027-01-02T00:04:50+08:00

reviewed_scope: 71955651f5a18285

## Findings

### t0284_test_f0001 - AC-0003「打开菜单不加载图片」用打开菜单前的旧变量充当证据，实际恒真

- 严重度：important
- 锚点：AC-0003；打开菜单若触发远程图片改写或 `/remote-images` 请求，所有测试仍全绿
- 位置：`tests/e2e/smoke.spec.ts:281`（另有 `tests/e2e/reader_toolbar.spec.ts:70-73` 只监听非 GET 写请求）
- 问题：`initialSrcdoc` 在点击图片按钮前读取（`tests/e2e/smoke.spec.ts:264`），菜单打开后再次断言 `expect(initialSrcdoc).not.toContain('/remote-images?url=')` 检查的是打开前的字符串，与「打开菜单不加载图片」无关，必然通过；该测试也未监听任何 `/remote-images` 请求。`reader_toolbar.spec.ts` 的 `writes` 只收集 `method !== 'GET'` 的同源写请求，GET 形态的代理图片请求不在监控范围；`reader_image_toolbar.test.tsx` / `MessageReader.test.tsx` 打开菜单后只断言 `posts` 为空（授权写入）或 `allowCalls` 未增，未断言 iframe `srcdoc` 在菜单打开期间保持不变。整条 AC-0003 的首段行为没有任何有效断言支撑。
- 建议：菜单打开后重新读取 `iframe.getAttribute('srcdoc')` 并断言与打开前一致且不含 `/remote-images?url=`，同时用 `page.on('request')` 统计打开菜单至授权前的 `/remote-images` 请求为 0（reader_toolbar 测试同步放宽到全部请求），组件测试补充菜单打开期间 `srcdoc` 不含代理地址的断言。

### t0284_test_f0002 - 改写后端搜索测试时把 `page.total == 1` 弱化为 `page.total >= 1`

- 严重度：important
- 锚点：测试可信（危险模式：弱化断言 `>=`）；搜索错误命中同账号另一封无关邮件时仍通过
- 位置：`tests/mail_core/test_search_recipients.py:146`
- 问题：原测试断言 `page.total == 1`（旧 `exact_sender` 语义），新测试 `test_full_sender_address_search_and_literal_match_context` 在同一独立账号下只写入两封邮件，仅 `first` 含查询串 `alice@example.org`，`second` 发件人 `bob@example.org`、主题/正文均不含该串；改为 `>= 1` 无正当理由，搜索若错误返回 `second`（`total=2` 且 `first` 仍排首位）测试仍通过。虽然下方 `assert second.id not in contexts` 对上下文做了否证，但分页结果本身的错误命中不再被拦截。
- 建议：恢复精确断言 `assert page.total == 1`，并补充 `assert [m.id for m in page.items] == [first.id]` 或 `assert second.id not in {m.id for m in page.items}`。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：不适用（Round 1）
- 改测方向复核：无迁就实现的改测。既有用例的预期修改均有 AC-0007/AC-0008 规格依据（账户信息折叠区改收件账号标注、横幅改 `MR16` 图标、发件人快筛入口移除后的搜索替换）；`tests/e2e/full_stack.spec.ts` 回复引用断言从 `/写道/` 改为 `/Reply in second conversation\./` 对应新建纯文本回复链夹具，仍校验引用当前邮件正文；旧全栈测试中因快筛入口移除而失效的用例按「测试策略」以独立邮件、回复链和完整发件地址搜索用例替换，`加载更早验证码` 分页仍有 `src/frontend/src/components/code_folder.test.tsx` 覆盖。
- 本轮新发现：2 条（1 条恒真/无效断言、1 条弱化断言，均为 important）
- 未进表的提示：(1) AC-0006 中「转发」作用于当前邮件未单独断言，仅标记与回复在真实会话切换用例验证，转发依赖既有 `correspondence.test.tsx` 与同一选中目标逻辑，可择机补一条会话切换后的转发断言；(2) `tests/e2e/reader_toolbar.spec.ts:75-77` 用 `expect(geometry.imageStroke).toBe(geometry.replyStroke)` 比较颜色，若三按钮 svg 选择器均失效会得到 `null === null`，建议补充非空前置断言（非 AC 阻断，低风险）。(3) 黑盒证据 `.scratch/e2e_t0284/` 日志齐全（stub 39/24 项、真实 FastAPI+Worker+PG+IMAP 17 项），与本次修改目标相关，无缺失。
- 总体判断：测试覆盖整体扎实且黑盒证据真实，但 AC-0003 首段行为仅靠恒真断言充数，另有后端搜索断言被无理由弱化，按规则阻断 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 纯文本/内嵌图隐藏按钮与无横幅，`reader_toolbar.spec.ts` 360/1440 双主题校验图标尺寸/描边与回复转发一致、标题不遮挡、无旧横幅与下拉箭头。
- AC-0002：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 覆盖默认拦截/单封/发件人/双授权四态与撤销后重取，`MessageReader.test.tsx` 覆盖切信与切译文状态保持，`smoke.spec.ts` 覆盖重载后状态与可访问名称。
- AC-0003：TICK-VOID，re_verified。`smoke.spec.ts:281` 用打开菜单前的旧 srcdoc 变量作断言，恒真无效，其余用例也未监听菜单打开期间的远程图片请求；「打开菜单不加载图片」无有效测试支撑。
- AC-0004：TICK-VALID，re_verified。`message_navigation.spec.ts` 拦截邮件零 `/remote-images` 请求且 CSP 阻断直连，`smoke.spec.ts` 放行后仅本站代理且 CSP 锁定 self，后端 `test_remote_images_api.py` 与 `test_remote_image_proxy.py` 覆盖撤销后单封保留、其余 403、旧链接经实时授权校验。
- AC-0005：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 覆盖空历史、仅当前、未确认 pending、503 保留原信与错误反馈、快慢响应串信不沿用，`full_stack.spec.ts` 用真实 IMAP 回复链与同址独立通知核对显隐。
- AC-0006：TICK-VALID，re_verified。`full_stack.spec.ts` 真实多封会话默认历史且原信不重复、单封/会话双向切换、独立邮件后跨组恢复、列表顺序与选中不变、回复与标记作用当前邮件。
- AC-0007：TICK-VALID，re_verified。组件测试与 `smoke.spec.ts` 覆盖移除账户信息折叠区、收件地址与账号同免重复/不同就近标注、五类地址复制按钮与手机 360px 长地址完整换行。
- AC-0008：TICK-VALID，re_verified。`reader_toolbar.spec.ts`/`message_navigation.spec.ts`/`full_stack.spec.ts` 核对宽窄屏无发件人菜单与「查看该地址的来信」入口，完整发件地址搜索命中上下文、翻页至 offset=100、打开原信及验证码目录打开原信。

coverage = 7 / 8

verdict: FAIL

## Round 2 (2027-01-02T00:19:14+08:00)

reviewed_scope: 66464450fa13843b

### 前轮 finding 复核

- t0284_test_f0001（important）：已消除。`tests/e2e/smoke.spec.ts:287-296` 在点击打开菜单后重新读取 `iframe.srcdoc` 断言与打开前 `initialSrcdoc` 相等且不含 `/remote-images?url=`，并在打开菜单前注册 `page.on('request')` 统计 `/remote-images` 与 `tracker.test` 请求为 0，按 Escape 关闭后再验；同文件 `tests/e2e/smoke.spec.ts:299` 在放行后轮询同一监听器确认捕获到代理请求，为正对照，证明监听器有效。`tests/e2e/reader_toolbar.spec.ts:79-116` 对 360/1440×light/dark 同样在键盘打开菜单后重读 srcdoc 断言不变、请求为 0，关闭后复验。`src/frontend/src/components/MessageReader.test.tsx:747-751` 在组件测试中补上菜单打开前后 srcdoc 相等且不含代理地址的断言。已不再使用打开前的旧变量充当唯一证据。
- t0284_test_f0002（important）：已消除。`tests/mail_core/test_search_recipients.py:139-147` 恢复精确断言 `[m.id for m in page.items] == [first.id]`、`page.total == 1` 与 `second.id not in {m.id for m in page.items}`；无关夹具为不同地址 `bob@other.test`。命中上下文断言也明确为 `contexts[first.id].startswith("发件人")`、包含查询串且 `second.id not in contexts`，并保留收件人上下文与缺失查询断言。弱化 `>=` 已移除。

### Findings

本轮无新 finding。

## 结论

- 前轮 finding 复核（Round 2）：f0001 按当前 diff 核实真修（菜单打开后重读 srcdoc + 请求监听含正向对照，e2e 与组件测试三处均覆盖）；f0002 已恢复精确 `total == 1` 与结果列表断言并隔离无关夹具。
- 改测方向复核：无迁就实现的改测；本轮测试修改均为补齐或恢复有效断言，与 `MessageReader.tsx` 抽取共享放行生命周期后的行为一致，未削弱既有预期。
- 本轮新发现：0 条
- 未进表的提示：(1) `tests/e2e/reader_toolbar.spec.ts:3` 的 `setNarrowViewport` 导入在旧 t104 用例被替换后已不再使用，纯风格清理，不影响运行；(2) 前轮提示的 `geometry` 颜色 `null === null` 隐患已在 `tests/e2e/reader_toolbar.spec.ts:73-77` 补非空断言，已消除；(3) 黑盒证据 `.scratch/e2e_t0284/` 各日志时间戳（00:10-00:17）晚于修复文件（00:09），stub 全量 39、stub 靶向 24、真实全栈 17、前端 vitest 780、后端靶向 67、OpenAPI/CSS/tsc 检查均通过，证据真实且与本次修改目标相关。
- 总体判断：前轮 2 条 blocking 均已消除，AC-0003 现有真实有效断言支撑，无未解决 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 纯文本/内嵌图隐藏按钮与无横幅，`reader_toolbar.spec.ts` 360/1440 双主题校验图标尺寸/描边非空且与回复转发一致、标题不遮挡、无旧横幅与下拉箭头。
- AC-0002：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 覆盖默认拦截/单封/发件人/双授权四态与撤销后重取，`MessageReader.test.tsx` 覆盖切信与切译文状态保持，`smoke.spec.ts` 覆盖重载后状态与可访问名称。
- AC-0003：TICK-VALID，re_verified。`smoke.spec.ts:276-302`、`reader_toolbar.spec.ts:79-116` 在菜单打开后重读 srcdoc 断言不变并监听 `/remote-images`/`tracker.test` 请求为 0（smoke 放行后正对照捕获代理请求），`MessageReader.test.tsx:747-751` 补菜单期间 srcdoc 断言；`reader_image_toolbar.test.tsx` 与 `MessageReader.test.tsx:1299-1342` 覆盖待提交禁用重复授权、失败保留原状态可重试、迟到失败隔离；后端 `test_remote_images_api.py` 与 `test_remote_image_proxy.py` 覆盖单封/发件人授权范围、无效发件人与撤销。
- AC-0004：TICK-VALID，re_verified。`message_navigation.spec.ts` 拦截邮件零 `/remote-images` 请求且 CSP 阻断直连，`smoke.spec.ts` 放行后仅本站代理且 CSP 锁定 self，后端 `test_remote_images_api.py` 与 `test_remote_image_proxy.py` 覆盖撤销后单封保留、其余 403、旧链接经实时授权校验。
- AC-0005：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 覆盖空历史、仅当前、未确认 pending、503 保留原信与错误反馈、快慢响应串信不沿用，`full_stack.spec.ts` 用真实 IMAP 回复链与同址独立通知核对显隐。
- AC-0006：TICK-VALID，re_verified。`full_stack.spec.ts` 真实多封会话默认历史且原信不重复、单封/会话双向切换、独立邮件后跨组恢复、列表顺序与选中不变、回复与标记作用当前邮件。
- AC-0007：TICK-VALID，re_verified。组件测试与 `smoke.spec.ts` 覆盖移除账户信息折叠区、收件地址与账号同免重复/不同就近标注、五类地址复制按钮与手机 360px 长地址完整换行。
- AC-0008：TICK-VALID，re_verified。`reader_toolbar.spec.ts`/`message_navigation.spec.ts`/`full_stack.spec.ts` 核对宽窄屏无发件人菜单与「查看该地址的来信」入口，完整发件地址搜索命中上下文、翻页至 offset=100、打开原信及验证码目录打开原信。

coverage = 8 / 8

verdict: PASS

## Round 3 (2027-01-02T00:23:22+08:00)

reviewed_scope: a09fd748a5e7772e

### 前轮 finding 复核

- t0284_test_f0001（important）：仍为已消除。当前 worktree 中相关测试文件时间戳未变（`tests/e2e/smoke.spec.ts`、`tests/e2e/reader_toolbar.spec.ts`、`src/frontend/src/components/MessageReader.test.tsx` 均为 2027-01-02T00:09:08），Round 2 核实的三处断言（菜单打开后重读 `srcdoc` 不用旧变量、`/remote-images`/`tracker.test` 请求监听含 `smoke.spec.ts:299` 正对照、组件测试菜单期间 `srcdoc` 断言）保持有效。
- t0284_test_f0002（important）：仍为已消除。`tests/mail_core/test_search_recipients.py` 时间戳未变（2027-01-02T00:09:08），`total == 1` 与结果列表精确断言、无关地址夹具隔离保持不变。
- 自 Round 2 后交付代码与测试未变（diff 仅 `docs/tasks/t0284_reader_image_toolbar/progress.md` 收尾报告证据路径由花括号写法改为明确路径列表，属流程文件且按规则不计入 scope 指纹）；新 scope 仅由 progress.md 验证声明绑定变化产生。

### Findings

本轮无新 finding。

## 结论

- 前轮 finding 复核（Round 3）：f0001、f0002 仍为已消除，当前交付代码与测试相对 Round 2 无变化，无需重新取证。
- 改测方向复核：无（本轮无测试改动）。
- 本轮新发现：0 条
- 未进表的提示：(1) `progress.md` 收尾报告与 `summary.md` 所列 `.scratch/e2e_t0284/` 证据文件均已核对存在：`frontend_vitest.log`、`backend_targeted.log`、`backend_round2_search.log`、`checks.log`、`stub_e2e.log`、`message_navigation_reader_smoke.log`、`full_stack.log`、`api.log`、`worker.log`、`summary.md`，时间戳均在修复文件之后，与修改目标相关；(2) Round 2 提示的 `setNarrowViewport` 未使用导入仍存在，属非阻断风格清理。
- 总体判断：前轮 blocker 均已消除且交付代码/测试未变，证据路径完整可查，无未解决 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 纯文本/内嵌图隐藏按钮与无横幅，`reader_toolbar.spec.ts` 360/1440 双主题校验图标尺寸/描边非空且与回复转发一致、标题不遮挡、无旧横幅与下拉箭头。
- AC-0002：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 覆盖默认拦截/单封/发件人/双授权四态与撤销后重取，`MessageReader.test.tsx` 覆盖切信与切译文状态保持，`smoke.spec.ts` 覆盖重载后状态与可访问名称。
- AC-0003：TICK-VALID，re_verified。`smoke.spec.ts:276-302`、`reader_toolbar.spec.ts:79-116` 在菜单打开后重读 srcdoc 断言不变并监听 `/remote-images`/`tracker.test` 请求为 0（smoke 放行后正对照捕获代理请求），`MessageReader.test.tsx:747-751` 补菜单期间 srcdoc 断言；`reader_image_toolbar.test.tsx` 与 `MessageReader.test.tsx:1299-1342` 覆盖待提交禁用重复授权、失败保留原状态可重试、迟到失败隔离；后端 `test_remote_images_api.py` 与 `test_remote_image_proxy.py` 覆盖单封/发件人授权范围、无效发件人与撤销。
- AC-0004：TICK-VALID，re_verified。`message_navigation.spec.ts` 拦截邮件零 `/remote-images` 请求且 CSP 阻断直连，`smoke.spec.ts` 放行后仅本站代理且 CSP 锁定 self，后端 `test_remote_images_api.py` 与 `test_remote_image_proxy.py` 覆盖撤销后单封保留、其余 403、旧链接经实时授权校验。
- AC-0005：TICK-VALID，re_verified。`reader_image_toolbar.test.tsx` 覆盖空历史、仅当前、未确认 pending、503 保留原信与错误反馈、快慢响应串信不沿用，`full_stack.spec.ts` 用真实 IMAP 回复链与同址独立通知核对显隐。
- AC-0006：TICK-VALID，re_verified。`full_stack.spec.ts` 真实多封会话默认历史且原信不重复、单封/会话双向切换、独立邮件后跨组恢复、列表顺序与选中不变、回复与标记作用当前邮件。
- AC-0007：TICK-VALID，re_verified。组件测试与 `smoke.spec.ts` 覆盖移除账户信息折叠区、收件地址与账号同免重复/不同就近标注、五类地址复制按钮与手机 360px 长地址完整换行。
- AC-0008：TICK-VALID，re_verified。`reader_toolbar.spec.ts`/`message_navigation.spec.ts`/`full_stack.spec.ts` 核对宽窄屏无发件人菜单与「查看该地址的来信」入口，完整发件地址搜索命中上下文、翻页至 offset=100、打开原信及验证码目录打开原信。

coverage = 8 / 8

verdict: PASS
