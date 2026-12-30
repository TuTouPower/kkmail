# Task review t0264（reviewer_focus: 代码）

- task：`t0264_message_links`
- spec：`docs/tasks/t0264_message_links/task.md`
- diff_anchor：`ed3692d8bb0c812da88e8fb4d006000cb3057cc0`
- target：`git diff ed3692d8bb0c812da88e8fb4d006000cb3057cc0`
- round：1
- reviewed_at：2026-12-30T13:54:16+08:00

reviewed_scope: 2a60476d56bb1c9d

## Findings

### t0264_code_f0001 - 普通预览入口也能直接展示正文内嵌图片

- 严重度：important
- 锚点：AC-0012，正文图片预览应保留原签名边界。
- 位置：`src/mail_core/api/mail.py:938`、`src/frontend/src/components/MessageReader.tsx:444`、`docs/blueprint/conventions.md:104`
- 问题：详情保留 is_inline 标记，阅读器却给全部匹配类型提供普通预览。已登录时对有文件名且类型匹配的内嵌 PNG 请求 /open，无需原 /preview 所要求的短期签名即可得到 inline 图片。原下载路径只允许 attachment。此问题不涉及未登录读取。
- 建议：后端按归档附件 is_inline 限制普通预览，内嵌附件保留下载，正文展示继续走签名路径。前端同步隐藏对应普通预览入口。

### t0264_code_f0002 - 首块通过校验后未判定剩余文本

- 严重度：important
- 锚点：AC-0011，无法可靠判定类型的附件应只下载。
- 位置：`src/mail_core/api/mail.py:943`、`src/mail_core/blobs/store.py:205`、`src/mail_core/mail/application/browser_files.py:22`
- 问题：声明 text/plain 的 .txt 文件，前 65536 字节是空格，随后含 NUL 或网页标记，仍返回 inline。首块后直接转发剩余流，增量解码也未检查文件结尾，单字节截断的 UTF-8 开头同样通过。nosniff 与 sandbox 限制脚本执行，但无法保证只下载。
- 建议：在决定响应头前对文本候选逐块校验完整内容，处理跨块标记与解码终态。复用已验证临时文件回卷，避免整份加载到内存。

### t0264_code_f0003 - 现有高复杂度渲染函数继续累积分支

- 严重度：minor
- 锚点：圈复杂度标准，新增分支后超过 15。
- 位置：`src/frontend/src/components/MessageList.tsx:622`、`src/frontend/src/components/MessageReader.tsx:358`
- 问题：列表行回调新增禁用、宽度判断后 CC 约 17，阅读器新增同步条件后 CC 约 110。行宽还需重复解析 SwipeRow 内部状态。
- 建议：将操作区宽度交给 SwipeRow 布局，集中计算原文获取状态。

## 结论

- 本轮新发现：3 条。
- 未进表的提示：净增且超阈值的文件包括 `src/mail_core/api/mail.py` 1192 行、`src/frontend/src/components/MessageList.tsx` 725 行、`tests/e2e/full_stack.spec.ts` 862 行。MessageReader 450 行但净减。排除自动生成的 OpenAPI 和 schema.ts。按 TS 语法树近似统计，排除嵌套函数后 App 19、MessageList 98、locate 10、SwipeRow 11，阅读器原有回调 10 至 17。
- 总体判断：静态核对安全、正确性、接口、资源、架构、失败反馈及文档契约。两项附件边界缺陷阻断通过，未运行测试。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:673` 直接按 UUID 查询，`src/frontend/src/components/MessageReader.tsx:85` 在列表未命中时使用定位结果。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/App.tsx:173` 登录后挂载定位组件，`src/frontend/src/components/message_tools.tsx:16` 仅接受 UUID 片段。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:34` 定位失败提示，复制失败可再次点击。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:30` 切详情，`src/frontend/src/components/MessageReader.tsx:282` 返回列表。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/api/mail.py:689` 读取原始归档流，未重组 MIME。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:49` 处理未归档、等待和失败，阅读器按邮件 ID 重挂载并取消旧请求。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:101` 以 pre 文本节点显示，`src/mail_core/api/mail.py:682` 沿用登录路由。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:83` 保存并恢复阅读器滚动位置，未新增整封下载或归档修改。
- AC-0009：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:106` 分离新标签和下载链接，后端转发原字节。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/api/mail.py:948` 使用浏览器原生 inline 处理，不依赖发信限额。
- AC-0011：TICK-VOID，re_verified。`src/mail_core/api/mail.py:946` 仅验证首块，见 t0264_code_f0002。
- AC-0012：TICK-VOID，re_verified。`src/mail_core/api/mail.py:938` 普通预览未排除内嵌图片，见 t0264_code_f0001。
- AC-0013：TICK-VALID，re_verified。`src/frontend/src/components/swipe_row.tsx:20` 仅点击提交，动作取当前行读状态。
- AC-0014：TICK-VALID，re_verified。`src/frontend/src/components/swipe_row.tsx:32` 限制方向、距离及禁用状态，反向收起。
- AC-0015：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:299` 滚动关闭，按邮件键绑定操作，失败显示反馈，原菜单和点击保留。

coverage = 15 / 15

verdict: FAIL

## Round 2 (2026-12-30T14:11:52+08:00)

reviewed_scope: f550303e50b0dfb0

### Findings

无新增。

### 结论

- t0264_code_f0001 已消除。`src/mail_core/blobs/access.py:84` 传递归档内嵌标记，`src/mail_core/mail/application/browser_files.py:20` 禁止内嵌附件普通预览，`src/frontend/src/components/MessageReader.tsx:445` 隐藏该入口。
- t0264_code_f0002 已消除。`src/mail_core/blobs/store.py:199` 完整校验后返回可回卷文件，`src/mail_core/mail/application/browser_files.py:31` 逐块检查文本至末尾并完成增量解码，`src/mail_core/api/mail.py:944` 回卷读取原文件。
- t0264_code_f0003 仍存在，非阻断。已核对 `docs/tasks/t0272_reader_action_simplification/task.md:5` 承接行宽与同步状态简化。
- 本轮新发现：0 条。
- 未进表的提示：净增且超阈值的文件有 `src/mail_core/api/mail.py` 1195 行、`src/frontend/src/components/MessageList.tsx` 725 行、同目录 `MessageList.test.tsx` 1442 行与 `MessageReader.test.tsx` 1661 行、`tests/e2e/full_stack.spec.ts` 908 行。生成契约排除。前轮复杂度提示仍适用，新增 verified_type 圈复杂度约 12。
- 总体判断：静态复核安全、正确性、接口、性能资源、架构、失败反馈及文档一致性，未发现遗留或新增阻断项。未运行测试。
- 系统性 follow-up：t0272。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:672` 独立定位，`src/frontend/src/components/MessageReader.tsx:85` 使用目标邮件补充列表缓存。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/App.tsx:201` 通过登录检查后挂载，`src/frontend/src/components/message_tools.tsx:16` 校验 UUID。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:34` 提示定位失败，复制失败后保留按钮。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:30` 打开详情，`src/frontend/src/components/MessageReader.tsx:282` 返回列表。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/api/mail.py:689` 由已校验的原始归档流生成文本。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:49` 轮询归档并展示状态，切换邮件时取消原请求。
- AC-0007：TICK-VALID，re_verified。`src/mail_core/api/mail.py:681` 沿用登录路由，`src/frontend/src/components/message_tools.tsx:101` 渲染文本节点。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:83` 还原滚动位置，原始归档只读。
- AC-0009：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:110` 分开下载与新标签预览，服务端回卷提供原始文件。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/api/mail.py:951` 返回原生 inline 响应，不经过发信逻辑。
- AC-0011：TICK-VALID，re_verified。`src/mail_core/mail/application/browser_files.py:22` 校验后缀、声明、内容特征及完整文本，不可靠时回退下载。
- AC-0012：TICK-VALID，re_verified。`src/mail_core/api/mail.py:933` 登录路径读取本地已验证文件，内嵌标记传入类型判定，失效附件返回 404。
- AC-0013：TICK-VALID，re_verified。`src/frontend/src/components/swipe_row.tsx:20` 点击操作按钮才提交当前行动作。
- AC-0014：TICK-VALID，re_verified。`src/frontend/src/components/swipe_row.tsx:32` 检查禁用、距离与方向，反滑或切行收起。
- AC-0015：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:622` 按邮件键绑定，滚动清空，单封操作失败有反馈，原点击和菜单保留。

coverage = 15 / 15

verdict: PASS

## Round 3 (2026-12-30T15:07:45+08:00)

- diff_anchor：`6ad8af45a4b2b36107b3134cb191d5903c25d956`
- target：`git diff 6ad8af45a4b2b36107b3134cb191d5903c25d956`

reviewed_scope: b1df7788ab5a3e88

### Findings

无新增。

### 结论

- 已对照新基线完整交付范围与前次实现 `098b8760`。生产代码差异限于基线 `src/frontend/src/store/mailStore.ts:168`，恢复持久状态时强制隐藏验证码，复制链接仍只含 UUID，登录后定位未覆盖隐藏设置。
- t0264_code_f0001 仍已消除。`src/frontend/src/components/MessageReader.tsx:445` 隐藏内嵌附件预览，`src/mail_core/mail/application/browser_files.py:20` 拒绝普通路径内联展示。
- t0264_code_f0002 仍已消除。`src/mail_core/mail/application/browser_files.py:31` 检查到文件末尾并结束增量解码，`src/mail_core/api/mail.py:944` 回卷后返回原字节。
- t0264_code_f0003 仍存在，非阻断，`docs/tasks/t0272_reader_action_simplification/task.md:5` 已承接。
- 本轮新发现：0 条。
- 未进表的提示：重新统计确认与 Round 2 相同。净增且超阈值的文件有 `src/mail_core/api/mail.py` 1195 行、`src/frontend/src/components/MessageList.tsx` 725 行、同目录 `MessageList.test.tsx` 1442 行和 `MessageReader.test.tsx` 1661 行、`tests/e2e/full_stack.spec.ts` 908 行。排除生成契约。函数分支与上轮相同，沿用上轮复杂度提示。
- 总体判断：重新核对安全、正确性、接口、性能资源、架构、失败反馈与文档一致性，重放未引入阻断项。下列证据均经本轮静态复核，未运行测试。
- 系统性 follow-up：t0272。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:672` 独立定位，`src/frontend/src/components/MessageReader.tsx:85` 使用目标邮件补充列表缓存。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/App.tsx:201` 通过登录检查后挂载，`src/frontend/src/components/message_tools.tsx:16` 校验 UUID。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:34` 提示定位失败，复制失败后保留按钮。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:30` 打开详情，`src/frontend/src/components/MessageReader.tsx:282` 返回列表。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/api/mail.py:689` 由已校验的原始归档流生成文本。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:49` 轮询归档并展示状态，切换邮件时取消原请求。
- AC-0007：TICK-VALID，re_verified。`src/mail_core/api/mail.py:681` 沿用登录路由，`src/frontend/src/components/message_tools.tsx:101` 渲染文本节点。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:83` 还原滚动位置，原始归档只读。
- AC-0009：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:110` 分开下载与新标签预览，服务端回卷提供原始文件。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/api/mail.py:951` 返回原生 inline 响应，不经过发信逻辑。
- AC-0011：TICK-VALID，re_verified。`src/mail_core/mail/application/browser_files.py:22` 校验后缀、声明、内容特征及完整文本，不可靠时回退下载。
- AC-0012：TICK-VALID，re_verified。`src/mail_core/api/mail.py:933` 登录路径读取本地已验证文件，内嵌标记传入类型判定，失效附件返回 404。
- AC-0013：TICK-VALID，re_verified。`src/frontend/src/components/swipe_row.tsx:20` 点击操作按钮才提交当前行动作。
- AC-0014：TICK-VALID，re_verified。`src/frontend/src/components/swipe_row.tsx:32` 检查禁用、距离与方向，反滑或切行收起。
- AC-0015：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:622` 按邮件键绑定，滚动清空，单封操作失败有反馈，原点击和菜单保留。

coverage = 15 / 15

verdict: PASS

## Round 4 (2026-12-30T15:20:25+08:00)

- diff_anchor：`0d2140b2f7f213c9458f22d8dfa2ade69379a414`
- target：`git diff 0d2140b2f7f213c9458f22d8dfa2ade69379a414`

reviewed_scope: 4600bb40765ef349

### Findings

无新增。

### 结论

- 对照上轮实现 `51bc4e2e`，生产代码仅 `src/frontend/src/components/verification_codes.tsx:39` 继承近期验证码分隔线调整。`src/frontend/src/design-system/tokens.css:65` 和 `:99` 均已定义 --line。变更限于近期验证码记录，虚拟邮件行尺寸及触摸处理未变。
- t0264_code_f0001 已消除。`src/frontend/src/components/MessageReader.tsx:445` 与 `src/mail_core/mail/application/browser_files.py:20` 仍分别阻止展示入口与内嵌附件普通预览。
- t0264_code_f0002 已消除。`src/mail_core/mail/application/browser_files.py:31` 逐块校验至解码结束，`src/mail_core/api/mail.py:944` 复位文件指针。
- t0264_code_f0003 仍存在，非阻断，已由 `docs/tasks/t0272_reader_action_simplification/task.md:5` 承接。
- 本轮新发现：0 条。
- 未进表的提示：净增超阈值文件仍为 `src/mail_core/api/mail.py` 1195 行、`src/frontend/src/components/MessageList.tsx` 725 行、同目录 `MessageList.test.tsx` 1442 行和 `MessageReader.test.tsx` 1661 行、`tests/e2e/full_stack.spec.ts` 908 行。排除生成契约。复杂度同上轮，无新增分支。
- 总体判断：按新基线静态核对安全、正确性、接口、性能资源、架构、失败反馈及文档一致性，未发现阻断项。未运行测试。
- 系统性 follow-up：t0272。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/api/mail.py:672` 独立定位，`src/frontend/src/components/MessageReader.tsx:85` 使用目标邮件补充列表缓存。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/App.tsx:201` 通过登录检查后挂载，`src/frontend/src/components/message_tools.tsx:16` 校验 UUID。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:34` 提示定位失败，复制失败后保留按钮。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:30` 打开详情，`src/frontend/src/components/MessageReader.tsx:282` 返回列表。
- AC-0005：TICK-VALID，re_verified。`src/mail_core/api/mail.py:689` 由已校验的原始归档流生成文本。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:49` 轮询归档并展示状态，切换邮件时取消原请求。
- AC-0007：TICK-VALID，re_verified。`src/mail_core/api/mail.py:681` 沿用登录路由，`src/frontend/src/components/message_tools.tsx:101` 渲染文本节点。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:83` 还原滚动位置，原始归档只读。
- AC-0009：TICK-VALID，re_verified。`src/frontend/src/components/message_tools.tsx:110` 分开下载与新标签预览，服务端回卷提供原始文件。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/api/mail.py:951` 返回原生 inline 响应，不经过发信逻辑。
- AC-0011：TICK-VALID，re_verified。`src/mail_core/mail/application/browser_files.py:22` 校验后缀、声明、内容特征及完整文本，不可靠时回退下载。
- AC-0012：TICK-VALID，re_verified。`src/mail_core/api/mail.py:933` 登录路径读取本地已验证文件，内嵌标记传入类型判定，失效附件返回 404。
- AC-0013：TICK-VALID，re_verified。`src/frontend/src/components/swipe_row.tsx:20` 点击操作按钮才提交当前行动作。
- AC-0014：TICK-VALID，re_verified。`src/frontend/src/components/swipe_row.tsx:32` 检查禁用、距离与方向，反滑或切行收起。
- AC-0015：TICK-VALID，re_verified。`src/frontend/src/components/MessageList.tsx:622` 按邮件键绑定，滚动清空，单封操作失败有反馈，原点击和菜单保留。

coverage = 15 / 15

verdict: PASS
