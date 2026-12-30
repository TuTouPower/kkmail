# Task review t0264（reviewer_focus: 测试）

- task：`t0264_message_links`
- spec：`docs/tasks/t0264_message_links/task.md`
- diff_anchor：`ed3692d8bb0c812da88e8fb4d006000cb3057cc0`
- target：`git diff ed3692d8bb0c812da88e8fb4d006000cb3057cc0`
- round：1
- reviewed_at：2026-12-30T13:53:50+08:00

reviewed_scope: 2a60476d56bb1c9d

## Findings

### t0264_test_f0001 - 已登录首屏外直达缺少验证

- 严重度：important
- 锚点：AC-0001
- 位置：`tests/e2e/full_stack.spec.ts:819`、`tests/e2e/full_stack.spec.ts:847`
- 问题：样本从首页直接点击，第二上下文走登录后恢复。即使已登录冷启动只能打开列表已加载邮件，现有测试也会通过。单独调用定位接口无法验证阅读器能显示列表外目标。
- 建议：第二上下文先登录并确认首批结果不含目标，再打开复制链接，断言账号及唯一正文。

### t0264_test_f0002 - 原文缺失及异步切换无测试

- 严重度：important
- 锚点：AC-0006
- 位置：`src/frontend/src/components/message_tools.test.tsx:31`、`tests/e2e/full_stack.spec.ts:828`
- 问题：组件立即收到成功响应，黑盒只等待 MIME 成功出现。去掉进度、失败提示或让旧信响应覆盖新信均不会触发失败。
- 建议：从缺失原文响应开始，验证进度、失败提示及正文可读，切换邮件后再释放前一请求并检查页面。

### t0264_test_f0003 - 关闭原文没有效果断言

- 严重度：important
- 锚点：AC-0008
- 位置：`tests/e2e/full_stack.spec.ts:829`
- 问题：点击关闭后直接操作附件。关闭无效或阅读位置跳回顶部，附件仍可自动滚入视口，测试照样通过。
- 建议：从非零位置展开，再滚动后关闭，立即核对原文消失及阅读位置恢复，并检查无整信下载入口和原文未改。

### t0264_test_f0004 - PDF 偏好与发信额度独立性无测试

- 严重度：important
- 锚点：AC-0010
- 位置：`tests/e2e/full_stack.spec.ts:57`、`tests/e2e/full_stack.spec.ts:830`、`tests/mail_core/test_message_links.py:8`
- 问题：唯一 PDF 夹具是伪装脚本，浏览器只打开小文本。文件头判型无法验证有效 PDF 在下载偏好下交给浏览器，也无法检出误套发信限额。
- 建议：用有效 PDF 对照浏览器默认与下载设置，另用超过发信限额的接收附件核对预览及下载内容完整。

### t0264_test_f0005 - 滑动后行复用与请求失败缺少验证

- 严重度：important
- 锚点：AC-0015
- 位置：`src/frontend/src/components/swipe_row.test.tsx:13`、`tests/e2e/full_stack.spec.ts:860`
- 问题：固定两行没有滚动或复用，也不发请求。手机实测停在删除按钮露出。操作错挂到其他行或单封请求失败无提示时，既有桌面菜单测试仍可通过。
- 建议：在真实列表展开操作后滚动至原行卸载，检查其他行无遗留操作，再点击新行动作并制造请求失败，断言目标及错误反馈。

## 结论

- 改测方向复核：无迁就实现。旧 E2E 夹具增加附件并换主题以区分旧样本，原断言保留。
- 危险模式扫描：未删改原断言、放宽原超时或替代真实操作。新增 PG 条件跳过仅限无数据库环境，真实全栈日志另证归档路径。剪贴板和 HTTP 模拟位于边界，滑动回调只证组件行为。未发现独占、静默抑错或条件弱化。
- 黑盒核查：`.scratch/e2e_t0264/full_stack.log` 确认隔离 PG、IMAP、FastAPI、Worker 和 Chromium 全部 14 项通过，含第 14 项新场景。静态复核，未重跑。
- 本轮新发现：5 条。
- 未进表的提示：可补外部请求计数、伪装文件响应头、多选时横滑及无效链接具体错误文案。
- 总体判断：5 项核心行为缺少可检出回归的断言。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。`full_stack.spec.ts:819` 目标已在首屏，未覆盖已登录直达列表外邮件。
- AC-0002：TICK-VALID，re_verified。`full_stack.spec.ts:826,847-850` 核对地址与登录恢复，`message_tools.test.tsx:17-20` 拒绝外站目标。
- AC-0003：TICK-VALID，re_verified。`test_local_source_keeps_wire_headers` 验证缺失返回 404，`message_tools.test.tsx:14-36` 验证无效地址告警、未选信及复制重试。
- AC-0004：TICK-VALID，re_verified。`full_stack.spec.ts:841-853` 验证 360px 直达并返回，既有认证和选信场景通过。
- AC-0005：TICK-VALID，re_verified。`test_local_source_keeps_wire_headers` 比较完整折行及重复报头，`full_stack.spec.ts:828` 核实 MIME。
- AC-0006：TICK-VOID，re_verified。`message_tools.test.tsx:31` 只模拟成功，缺失、失败和切换均未断言。
- AC-0007：TICK-VALID，re_verified。`message_tools.test.tsx:38-39` 核对文字及无图片节点，`full_stack.spec.ts:845` 验证 401。
- AC-0008：TICK-VOID，re_verified。`full_stack.spec.ts:829` 只点击关闭，未检查阅读位置。
- AC-0009：TICK-VALID，re_verified。`test_inline_types` 覆盖六类判型，`full_stack.spec.ts:830-840` 核对新页原内容、原信保留和独立下载。
- AC-0010：TICK-VOID，re_verified。`full_stack.spec.ts:830-840` 未触及 PDF 偏好或额度。
- AC-0011：TICK-VALID，re_verified。`test_inline_types` 与 `test_only_download` 验证活动内容、伪装、办公文档及压缩包均不允许内联。
- AC-0012：TICK-VALID，re_verified。`full_stack.spec.ts:846` 证实匿名访问返回 401，`src/mail_core/api/mail.py:934-957` 复核失效拒绝和本地文件流边界。
- AC-0013：TICK-VALID，re_verified。`swipe_row.test.tsx:26-38` 验证方向、点击目标和未删除，`full_stack.spec.ts:857-860` 实测触屏横滑。
- AC-0014：TICK-VALID，re_verified。`swipe_row.test.tsx:26-38` 验证斜向、反向和切换行，列表多选禁用见 `MessageList.tsx:622`。
- AC-0015：TICK-VOID，re_verified。`MessageList.test.tsx:673` 覆盖桌面菜单，`full_stack.spec.ts:860` 未覆盖复用及失败。

coverage = 15 / 15

verdict: FAIL

## Round 2 (2026-12-30T14:12:09+08:00)

reviewed_scope: f550303e50b0dfb0

### Findings

无。

### 结论

- t0264_test_f0001 已消除。`MessageReader.test.tsx:1643` 先确认初始列表无目标，真实定位组件和阅读器按片段显示独有正文及账号，缓存未变。跨浏览器登录由全栈场景另证。
- t0264_test_f0002 已消除。`message_tools.test.tsx:42` 模拟延迟、未归档和失败，检查进度与失败提示，切信后释放旧响应，核对旧内容未出现。
- t0264_test_f0003 已消除。同一用例从 120 滚至 340，关闭后回到 120，原文和下载链接均不存在。
- t0264_test_f0004 已消除。`full_stack.spec.ts:871` 用同一真实 PDF 分别验证 Chromium 扩展查看帧及成功下载。`test_large_incoming_file_has_no_outbound_limit` 在存储读取边界提供 11 MiB 数据，逐字节比较两个生产接口响应及处置头。
- t0264_test_f0005 已消除。`MessageList.test.tsx:1404` 在 360px 列表滚动使首行从 m0 变为 m32，操作区清空，单击后只请求 m32，409 时提示失败，多选时不展开。
- 改测方向复核：无迁就实现。`test_blob_verified_stream_a81.py:62` 补充普通附件标记，原断言不变。`.scratch/e2e_t0264/round_two.log:33` 显示旧定位器找不到 embed，新验证要求文件 URL 归属浏览器扩展帧，能区分站内页面和原生查看器。
- 危险模式复查：无删测、弱化断言及条件绕过。两种 PDF 偏好均必跑，下载导航中止仍须收到下载事件并核对成功。11 MiB 仅验证接口层，实际归档读取另有全栈小文件覆盖。
- 黑盒核查：`.scratch/e2e_t0264/pdf_verified.log` 记录隔离数据库、IMAP、FastAPI、Worker 及 Chromium 15 项通过，含第 14、15 项。静态复核未重跑。
- 本轮新发现：0 条。
- 未进表的提示：首屏外样本及虚拟列表复用由组件集成测试覆盖，未在 Chromium 独立重演这两种状态。
- 总体判断：前轮阻断项已消除，未发现新增阻断项。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageReader.test.tsx:1643` 验证首屏外正文和账号，`full_stack.spec.ts:820` 验证跨上下文直达。
- AC-0002：TICK-VALID，re_verified。`full_stack.spec.ts:833,854-857` 核实地址及登录恢复，`message_tools.test.tsx:14` 拒绝外站地址。
- AC-0003：TICK-VALID，re_verified。`test_local_source_keeps_wire_headers` 验证失效标识 404，`message_tools.test.tsx:14-36` 核实提示、未误选及复制重试。
- AC-0004：TICK-VALID，re_verified。`full_stack.spec.ts:848-860` 核实窄屏返回，既有认证和点击选信场景通过。
- AC-0005：TICK-VALID，re_verified。`test_local_source_keeps_wire_headers` 比较完整折行报头和原文，`full_stack.spec.ts:835` 核对 MIME。
- AC-0006：TICK-VALID，re_verified。`message_tools.test.tsx:42-74` 覆盖等待、失败、正文保留及旧响应隔离。
- AC-0007：TICK-VALID，re_verified。`message_tools.test.tsx:38-39` 验证图片标记仅作文本，`full_stack.spec.ts:852` 核实匿名拒绝。
- AC-0008：TICK-VALID，re_verified。`message_tools.test.tsx:59-65` 核对位置恢复及无整信下载，`api_original_source` 仅读归档。
- AC-0009：TICK-VALID，re_verified。`test_inline_types` 覆盖六类，`full_stack.spec.ts:837-847` 核对新页内容、原信和独立下载。
- AC-0010：TICK-VALID，re_verified。`full_stack.spec.ts:871` 验证两种 PDF 偏好，`test_large_incoming_file_has_no_outbound_limit` 核对 11 MiB 双接口响应。
- AC-0011：TICK-VALID，re_verified。`test_only_download` 与 `test_complete_text_validation_and_inline_boundary` 覆盖类型及分块尾部，`full_stack.spec.ts:881` 验证伪装文件强制下载。
- AC-0012：TICK-VALID，re_verified。`full_stack.spec.ts:853` 核实匿名 401，`test_complete_text_validation_and_inline_boundary` 排除内嵌图，`mail.py:934-957` 复核失效拒绝和本地读取。
- AC-0013：TICK-VALID，re_verified。`swipe_row.test.tsx:26-38` 核对方向和点击目标，`full_stack.spec.ts:864-867` 实测左滑。
- AC-0014：TICK-VALID，re_verified。`swipe_row.test.tsx:26-38` 核对斜滑、反向和换行，`MessageList.test.tsx:1440` 验证多选禁用。
- AC-0015：TICK-VALID，re_verified。`MessageList.test.tsx:1404` 验证虚拟滚动后动作归属和失败提示，原桌面菜单测试保留。

coverage = 15 / 15

verdict: PASS

## Round 3 (2026-12-30T15:07:54+08:00)

- diff_anchor：`6ad8af45a4b2b36107b3134cb191d5903c25d956`
- target：`git diff 6ad8af45a4b2b36107b3134cb191d5903c25d956`

reviewed_scope: b1df7788ab5a3e88

### Findings

无。

### 结论

- 重放复核：比对 `098b8760`，源码及测试差异仅为新基线 `mailStore.ts:168` 重载时遮盖验证码和对应回归用例。任务交付文件中定位、原文、附件和滑动路径及断言未变。
- t0264_test_f0001 仍已消除。`MessageReader.test.tsx:1643` 验证初始列表无目标时匹配正文与账号。
- t0264_test_f0002 仍已消除。`message_tools.test.tsx:42` 验证获取状态与失败，切信后才释放旧响应。
- t0264_test_f0003 仍已消除。`message_tools.test.tsx:59-65` 验证阅读位置从 340 返回 120，关闭后无原文和下载入口。
- t0264_test_f0004 仍已消除。`full_stack.spec.ts:871` 两种 PDF 偏好均执行，`test_large_incoming_file_has_no_outbound_limit` 比较 11 MiB 接口响应。
- t0264_test_f0005 仍已消除。`MessageList.test.tsx:1404` 核对虚拟滚动清空动作、目标 m32 和失败提示。
- 改测方向复核：无迁就实现。仅扩展 IMAP 与普通附件夹具，旧断言保留。PG 前置条件、两分支浏览器断言及模拟边界与上轮一致，未发现弱化或跳过关键行为。
- 黑盒核查：`.scratch/e2e_t0264/reopened.log` 记录隔离 PG、IMAP、FastAPI、Worker 和 Chromium 共 15 项通过，含验证码、跨设备直达、原文、附件及两种 PDF 偏好。仅静态审阅，未重跑。
- 本轮新发现：0 条。
- 未进表的提示：首屏外直达及虚拟行复用仍由组件集成测试覆盖。
- 总体判断：重放后前轮五项修复均有效，无新增阻断项。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageReader.test.tsx:1643` 验证首屏外正文和账号，`full_stack.spec.ts:820` 验证跨上下文直达。
- AC-0002：TICK-VALID，re_verified。`full_stack.spec.ts:833,854-857` 核实地址及登录恢复，`message_tools.test.tsx:14` 拒绝外站地址。
- AC-0003：TICK-VALID，re_verified。`test_local_source_keeps_wire_headers` 验证失效标识 404，`message_tools.test.tsx:14-36` 核实提示、未误选及复制重试。
- AC-0004：TICK-VALID，re_verified。`full_stack.spec.ts:848-860` 核实窄屏返回，既有认证和点击选信场景通过。
- AC-0005：TICK-VALID，re_verified。`test_local_source_keeps_wire_headers` 比较完整折行报头和原文，`full_stack.spec.ts:835` 核对 MIME。
- AC-0006：TICK-VALID，re_verified。`message_tools.test.tsx:42-74` 覆盖等待、失败、正文保留及旧响应隔离。
- AC-0007：TICK-VALID，re_verified。`message_tools.test.tsx:38-39` 验证图片标记仅作文本，`full_stack.spec.ts:852` 核实匿名拒绝。
- AC-0008：TICK-VALID，re_verified。`message_tools.test.tsx:59-65` 核对位置恢复及无整信下载，`api_original_source` 仅读归档。
- AC-0009：TICK-VALID，re_verified。`test_inline_types` 覆盖六类，`full_stack.spec.ts:837-847` 核对新页内容、原信和独立下载。
- AC-0010：TICK-VALID，re_verified。`full_stack.spec.ts:871` 验证两种 PDF 偏好，`test_large_incoming_file_has_no_outbound_limit` 核对 11 MiB 双接口响应。
- AC-0011：TICK-VALID，re_verified。`test_only_download` 与 `test_complete_text_validation_and_inline_boundary` 覆盖类型及分块尾部，`full_stack.spec.ts:881` 验证伪装文件强制下载。
- AC-0012：TICK-VALID，re_verified。`full_stack.spec.ts:853` 核实匿名 401，`test_complete_text_validation_and_inline_boundary` 排除内嵌图，`mail.py:934-957` 复核失效拒绝和本地读取。
- AC-0013：TICK-VALID，re_verified。`swipe_row.test.tsx:26-38` 核对方向和点击目标，`full_stack.spec.ts:864-867` 实测左滑。
- AC-0014：TICK-VALID，re_verified。`swipe_row.test.tsx:26-38` 核对斜滑、反向和换行，`MessageList.test.tsx:1440` 验证多选禁用。
- AC-0015：TICK-VALID，re_verified。`MessageList.test.tsx:1404` 验证虚拟滚动后动作归属和失败提示，原桌面菜单测试保留。

coverage = 15 / 15

verdict: PASS

## Round 4 (2026-12-30T15:20:32+08:00)

- diff_anchor：`0d2140b2f7f213c9458f22d8dfa2ade69379a414`
- target：`git diff 0d2140b2f7f213c9458f22d8dfa2ade69379a414`

reviewed_scope: 4600bb40765ef349

### Findings

无。

### 结论

- 新基线核对：相对 `51bc4e2e`，源码与测试仅 `verification_codes.tsx:39` 将近期验证码分隔线换为两种主题均定义的 `--line`。邮件行手势、阅读器、预览接口及测试断言无差异。
- t0264_test_f0001 已消除。`MessageReader.test.tsx:1643` 在首批列表无目标时校验账号与独有正文。
- t0264_test_f0002 已消除。`message_tools.test.tsx:42` 验证获取中、失败反馈与切信后迟到响应隔离。
- t0264_test_f0003 已消除。`message_tools.test.tsx:59-65` 关闭后回到非零位置，原文及整信下载入口均不存在。
- t0264_test_f0004 已消除。`full_stack.spec.ts:871` 复用同一文件验证两种浏览器设置，接口测试再对照 11 MiB 完整字节。
- t0264_test_f0005 已消除。`MessageList.test.tsx:1404` 核对滚动换行后旧动作消失、仅 m32 收到请求及失败反馈。
- 改测方向复核：无迁就实现。旧夹具仅补充附件及标记，旧断言保留。PG 环境条件未改变，未新增跳过、弱化或独占测试。
- 黑盒核查：新 `.scratch/e2e_t0264/reopened.log` 显示隔离 PG、IMAP、FastAPI、Worker 和 Chromium 共 15 项通过，耗时 1.3 分钟，第 13 至 15 项覆盖验证码、跨设备阅读与原生 PDF 双偏好。仅静态复核，未重跑。
- 本轮新发现：0 条。
- 未进表的提示：首屏外目标和虚拟行复用仍由组件集成测试覆盖。
- 总体判断：新基线保留原测试覆盖，无新增阻断项。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageReader.test.tsx:1643` 验证首屏外正文和账号，`full_stack.spec.ts:820` 验证跨上下文直达。
- AC-0002：TICK-VALID，re_verified。`full_stack.spec.ts:833,854-857` 核实地址及登录恢复，`message_tools.test.tsx:14` 拒绝外站地址。
- AC-0003：TICK-VALID，re_verified。`test_local_source_keeps_wire_headers` 验证失效标识 404，`message_tools.test.tsx:14-36` 核实提示、未误选及复制重试。
- AC-0004：TICK-VALID，re_verified。`full_stack.spec.ts:848-860` 核实窄屏返回，既有认证和点击选信场景通过。
- AC-0005：TICK-VALID，re_verified。`test_local_source_keeps_wire_headers` 比较完整折行报头和原文，`full_stack.spec.ts:835` 核对 MIME。
- AC-0006：TICK-VALID，re_verified。`message_tools.test.tsx:42-74` 覆盖等待、失败、正文保留及旧响应隔离。
- AC-0007：TICK-VALID，re_verified。`message_tools.test.tsx:38-39` 验证图片标记仅作文本，`full_stack.spec.ts:852` 核实匿名拒绝。
- AC-0008：TICK-VALID，re_verified。`message_tools.test.tsx:59-65` 核对位置恢复及无整信下载，`api_original_source` 仅读归档。
- AC-0009：TICK-VALID，re_verified。`test_inline_types` 覆盖六类，`full_stack.spec.ts:837-847` 核对新页内容、原信和独立下载。
- AC-0010：TICK-VALID，re_verified。`full_stack.spec.ts:871` 验证两种 PDF 偏好，`test_large_incoming_file_has_no_outbound_limit` 核对 11 MiB 双接口响应。
- AC-0011：TICK-VALID，re_verified。`test_only_download` 与 `test_complete_text_validation_and_inline_boundary` 覆盖类型及分块尾部，`full_stack.spec.ts:881` 验证伪装文件强制下载。
- AC-0012：TICK-VALID，re_verified。`full_stack.spec.ts:853` 核实匿名 401，`test_complete_text_validation_and_inline_boundary` 排除内嵌图，`mail.py:934-957` 复核失效拒绝和本地读取。
- AC-0013：TICK-VALID，re_verified。`swipe_row.test.tsx:26-38` 核对方向和点击目标，`full_stack.spec.ts:864-867` 实测左滑。
- AC-0014：TICK-VALID，re_verified。`swipe_row.test.tsx:26-38` 核对斜滑、反向和换行，`MessageList.test.tsx:1440` 验证多选禁用。
- AC-0015：TICK-VALID，re_verified。`MessageList.test.tsx:1404` 验证虚拟滚动后动作归属和失败提示，原桌面菜单测试保留。

coverage = 15 / 15

verdict: PASS
