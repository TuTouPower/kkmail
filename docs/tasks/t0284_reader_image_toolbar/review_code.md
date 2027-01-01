# Task review t0284（reviewer_focus: 代码）

- task：`t0284_reader_image_toolbar`
- spec：`docs/tasks/t0284_reader_image_toolbar/task.md`
- diff_anchor：`fa6c71c09a968135aa8e9c4c6ba329d1c918e903`
- target：`git diff fa6c71c09a968135aa8e9c4c6ba329d1c918e903`
- round：1
- reviewed_at：2027-01-02T00:07:25+08:00

reviewed_scope: 71955651f5a18285

## Findings

### t0284_code_f0001 - 图片放行请求生命周期重复实现

- 严重度：minor
- 锚点：代码质量（DRY）
- 位置：`src/frontend/src/components/MessageReader.tsx:143-173`
- 问题：`handleAllowMessageImages` 与 `handleAllowSenderImages` 逐行重复同一套请求生命周期（pending ref 守卫、`allowImagesAbortRef` 中止与切换、`allowingImages` 置位、错误清空、AbortError/切信隔离、`finishAllowImages` 收尾），仅接口调用、成功分支与失败文案不同；后续调整取消/重试/状态收尾时容易只改一处造成两条授权路径行为分叉。
- 建议：抽取共享执行函数（接收请求函数、成功回调与失败文案），两处只保留接口与成功后缓存更新差异。

## 结论

- 本轮新发现：1 条（minor）
- 未进表的提示：
    - 文件过大：`src/frontend/src/components/MessageReader.tsx` 479 行（本 task 净增约 65 行，超过实现源码 400 行 minor 阈值，单组件同时承载工具栏、三态图片菜单、邮件头、正文与同步状态，建议后续拆分）；`src/mail_core/api/mail.py` 1239 行（净增约 6 行，已超实现源码 800 行 important 阈值，本 task 仅追加详情授权字段与调用，建议后续拆出 API 模块）；测试文件 `src/frontend/src/components/MessageReader.test.tsx` 1734 行（净增 58 行）与 `tests/e2e/full_stack.spec.ts` 1161 行（净增 73 行）超过测试源码 600/1200 阈值；`src/frontend/src/design-system/components.css` 2035 行但本 task 净减 2 行，不命中。生成/baseline 大文件未计入。
    - 复杂度：`MessageReader` 组件内嵌大量条件与三元分支，手算远高于 15，本 task 继续在其中增加三态图标与菜单分支；未产出可观测缺陷，仅提示后续拆分。
    - 范围外观察：`docs/handoff.md` 仍保留旧 `MR12` 历史描述，属既有交接记录，不影响本 task 行为与当前 spec/blueprint。
- 总体判断：实现完整覆盖 8 条 AC，仅 1 条非阻断 minor；无未解决 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:322-365` 仅在 `html && hasRemoteImageContent` 时渲染唯一 `MR16` 按钮（`reader-action`、17px 图标、与回复/转发同灰），不含横幅/常驻文字/箭头/蓝色高亮；`src/frontend/src/lib/mailBody.ts:142-150` 与 `src/frontend/src/components/use_reader_translation.ts:61-64` 以原始正文重写内嵌图片后检测远程图片，纯文本与仅 `cid:` 内嵌图片不显示按钮；窄屏按钮不在 `MessageTools` 折叠组内，直接可操作。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/application/remote_images.py:64-91` 与 `src/mail_core/api/mail.py:763-783` 详情返回有效授权及单封/发件人依据；`MessageReader.tsx:133-138,325-341` 按 `remoteSenderAllowed` 优先渲染叠图/普通图片/带斜线图片及对应 `title`、`aria-label`，菜单状态同步，按钮原位不动；`use_reader_translation.ts:61-64` 使译文切换不改变按钮；`src/frontend/src/components/SettingsModal.tsx:99-100` 撤销发件人后清空并重取 detail 缓存，刷新/切信与有效授权一致。
- AC-0003：TICK-VALID，re_verified。`MessageReader.tsx:306-364` 打开菜单只切换弹层、不发请求；菜单提供 `仅加载本封图片` 与 `始终允许此发件人`，后者受 `can_allow_sender` 约束；ArrowUp/Down/Home/End + `usePopover` 初始焦点与 Escape 焦点恢复；`allowImagesPendingRef` 与菜单项 `disabled` 防止重复提交；失败仅显示就地 `role="alert"` 且保留原状态可重试；成功分支按 `targetId` 更新缓存、迟到/切信由 `controller.signal.aborted` 与 `selectedKey` 守卫隔离。
- AC-0004：TICK-VALID，re_verified。`buildMailSrcdoc` 维持 `img-src 'self' data: cid:` CSP，拦截态不产生远程请求；仅 `remote_images_allowed` 为真时后端签发代理映射并在前端重写 `src`/背景图（`src/mail_core/api/mail.py:432-441`、`src/frontend/src/lib/mailBody.ts:58-80,142-150`）；`src/mail_core/api/mail.py:1215-1216` 代理每次请求调用 `is_remote_images_allowed` 实时复核，`remote_image_authorization` 以 `message_allowed or sender_allowed` 判定，撤销发件人后单封放行仍可加载、其余及旧链接 403（后端真值表与代理测试覆盖）。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/correspondence.tsx:26-30,54-57,77-78` 会话查询按 `id` 启用与缓存，仅 `isSuccess && history.length > 0`（并过滤当前 id）时渲染切换按钮，空结果/仅当前/未确认/失败均无按钮；失败保留原信并输出 `role="alert"` 会话读取失败；`MessageReader.tsx:377` 以 `key={selected.id}` 重挂载并配合查询键隔离快速切信。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/store/mailStore.ts:129` 默认 `threadEnabled: true`，`correspondence.tsx:54-67` 历史排除当前邮件且原信由 `MessageReader` 单独渲染一次，按钮支持会话/单封双向切换；单封模式切独立邮件后无按钮但 `threadEnabled` 保留，切到另一组会话仍显示 `查看会话` 并可恢复；切换仅改 store 布尔值，不重排列表或改变 `selectedKey`，回复/转发/标记仍取当前 `selected.id`。
- AC-0007：TICK-VALID，re_verified。`MessageReader.tsx:366-407` 移除「账户信息」折叠区与发件人省略号菜单，保留发件人、收件人、抄送、可信收件别名；`recipientAddressSet` 与 `showAccount` 仅在收件地址集合不含所属账号时于 `MR07` 附近渲染 `收件账号：`；合法地址继续经 `CopyAddress`/`RecipientList` 提供复制；`src/frontend/src/design-system/components.css:1378-1419` 为地址行与复制文本设置 `flex-wrap`、`max-width:100%`、`overflow-wrap:anywhere` 与 `white-space:normal`，长地址完整换行。
- AC-0008：TICK-VALID，re_verified。发件人省略号菜单及 `quickSender` 全链路（`mailStore.ts`、`App.tsx`、`MessageList.tsx`、`use_mail_list_queries.ts`、`mailCore.ts`）已移除，`MessageTools` 窄屏更多操作亦无「查看该地址的来信」；后端删除 `exact_sender` 旁路（`src/mail_core/api/mail.py`、`src/mail_core/search/index.py`、`src/mail_core/mail/application/search.py`），普通搜索经 `from_text ILIKE` 仍命中完整发件地址，`match_contexts` 命中上下文、游标翻页与列表打开原信能力保留，OpenAPI 与生成类型同步。

coverage = 8/8

verdict: PASS

## Round 2 (2027-01-02T00:21:14+08:00)

reviewed_scope: 66464450fa13843b

### Findings

本轮无新增 finding。

### 结论

- 前轮 finding 复核（Round 2）：t0284_code_f0001（minor）已消除。`src/frontend/src/components/MessageReader.tsx:139-168` 抽取 `runAllowImages` 与 `finishAllowImages`，两条授权路径只保留请求函数、成功缓存更新/失效范围与失败文案差异；`allowImagesPendingRef` 防重入、切信 abort 与 ref 清空（`:100-106`）、`controller.signal.aborted` 与 `selectedKey` 双守卫（`:150-154`）、失败仅写错误并保留原授权状态、`finally` 收尾均保持等价行为，未发现重构引入的行为分叉。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大：`src/frontend/src/components/MessageReader.tsx` 474 行（本 task 净增约 60 行，超实现源码 400 行 minor 阈值）；`src/mail_core/api/mail.py` 1239 行（净增约 6 行，超实现源码 800 行 important 阈值，本 task 仅追加授权依据字段与调用）；`src/frontend/src/components/MessageReader.test.tsx` 1739 行与 `tests/e2e/full_stack.spec.ts` 1161 行超测试源码阈值；`src/frontend/src/components/reader_image_toolbar.test.tsx` 355 行、`tests/e2e/smoke.spec.ts` 404 行、`tests/e2e/reader_toolbar.spec.ts` 126 行未超阈值；`components.css` 2035 行但本 task 净减 2 行，不命中。
    - 复杂度：`MessageReader` 组件内嵌较多条件与三元分支，本 task 继续加入三态图标与菜单分支；未产出可观测缺陷，仅提示后续拆分。
    - 范围外观察：`docs/handoff.md` 仍保留旧 `MR12` 历史描述，属既有交接记录，不影响本 task 行为与当前 spec/blueprint。
- 总体判断：前轮 minor 已修且无新问题，8 条 AC 实现层均有真实代码与契约支撑，无未解决 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:317-336` 仅在 `detail && !isPendingArchive && html && hasRemoteImageContent` 时于操作行渲染唯一 `MR16` 按钮（`reader-action`、17px 图标、与回复/转发同 `.reader-action` 灰线），无横幅/常驻文字/箭头/蓝色高亮；`:356-358` 已移除全部 `MR12/MR13` 横幅分支；`use_reader_translation.ts:61-64` 与 `mailBody.ts:81-89,142-148` 以原始正文+cid 重写后检测远程图片，纯文本与仅内嵌图不显示按钮；按钮为 `MessageTools` 兄弟节点而非折叠组内成员，窄屏可直接操作。
- AC-0002：TICK-VALID，re_verified。`mail_core/mail/application/remote_images.py:74-101` 与 `api/mail.py:766-780` 统一授权判定并返回有效授权与单封/发件人依据；`MessageReader.tsx:133-138,320-336` 按 `remoteSenderAllowed` 优先推导叠图/普通图/带斜线图与 `title`/`aria-label`，`:356-358` 菜单状态同步，触发按钮原位不动；`use_reader_translation.ts:61-64` 使译文切换不改变按钮；`SettingsModal.tsx:93-101` 撤销发件人后取消并清空 `detail` 缓存，刷新/切信重取后与服务端真值一致。
- AC-0003：TICK-VALID，re_verified。`MessageReader.tsx:330-336` 打开菜单只切换 popover，不发起任何请求；`:344-355` 提供「仅加载本封图片」与受 `can_allow_sender` 约束的「始终允许此发件人」；`:301-316` 支持 ArrowUp/Down/Home/End，`usePopover.ts:215-225,269-275` 提供初始焦点与 Escape/outside 焦点恢复；`:143-155` 以 `allowImagesPendingRef` 防重入、菜单项 `disabled` 同步禁用，失败保留原状态并仅在当前邮件写 `role="alert"`（`:378`），成功按 `targetId` 更新缓存，迟到/切信由 `controller.signal.aborted` 与 `selectedKey` 守卫隔离；`api/mail.py:766-780` 在无法规范化发件地址时 `can_allow_sender=false`。
- AC-0004：TICK-VALID，re_verified。`mailBody.ts:159` 维持 `img-src 'self' data: cid:` CSP，拦截态正文只含原始外链且无代理链接；`api/mail.py:779` 仅在有效授权时返回映射，`mailBody.ts:58-80,142-148` 重写 `src`/背景图为代理；`api/mail.py:1215-1216` 代理每次请求调用 `is_remote_images_allowed` 实时复核，`remote_images.py:67-71,98-101` 以 `message_allowed or sender_allowed` 计算有效授权，撤销发件人后单封放行仍可加载、其余及旧链接 403；`tests/mail_core/test_remote_images_allowlists.py:148-189` 与 `test_remote_image_proxy.py:471-522`、`test_remote_images_api.py` 覆盖四组合与撤销真值表。
- AC-0005：TICK-VALID，re_verified。`correspondence.tsx:26-30,51-57` 会话查询按 `id` 独立缓存并传 `signal`，仅 `messages.isSuccess && history.length > 0`（过滤当前 id）时渲染切换按钮（`:77-78`），空结果/仅当前/未确认 pending 均无按钮；`api/outgoing.py:276-284` 与 `mail/application/correspondence.py:110-148` 按同账号关联关系统计，同址独立通知不连接；`:61` 查询失败保留原信并显示 `role="alert"`；`MessageReader.tsx:372` 以 `key={selected.id}` 重挂载隔离快速切信。
- AC-0006：TICK-VALID，re_verified。`store/mailStore.ts:129` 默认 `threadEnabled: true`，`correspondence.tsx:57-66` 历史排除当前邮件且原信由 `MessageReader` 单独渲染一次；`:58,77-78` 按钮按 `thread` 显示「单封模式」/「查看会话」并双向切换；单封模式切独立邮件时无历史按钮但 `threadEnabled` 保留，切到另一组会话 `hasHistory` 重新为真可恢复；切换只改 store 布尔值，不重排列表或改变 `selectedKey`，回复/转发/标记取当前 `selected.id`。
- AC-0007：TICK-VALID，re_verified。`MessageReader.tsx:361-402` 移除「账户信息」折叠区与发件人省略号菜单，保留发件人、收件人、抄送、可信收件别名；`:62-74,362-363` 汇总 `toAddresses` 与 `to` 文本地址并仅在账号不在收件地址集合时于 `MR07` 内渲染 `收件账号：`；合法地址继续经 `CopyAddress`/`RecipientList` 复制；`design-system/components.css:1378-1419` 地址容器与复制文本设置 `flex-wrap`、`min-width:0`、`max-width:100%`、`white-space:normal` 与 `overflow-wrap:anywhere`，长地址完整换行。
- AC-0008：TICK-VALID，re_verified。`MessageReader.tsx`、`mailStore.ts`、`App.tsx`、`MessageList.tsx`、`use_mail_list_queries.ts`、`mailCore.ts` 已移除发件人省略号菜单与 `quickSender`/`exactSender` 全链路，`MessageTools` 无「查看该地址的来信」入口；后端删除 `exact_sender` 参数（`api/mail.py:626-684`、`application/search.py:107-120`、`search/index.py:244-299`），普通搜索仍经 `from_text ILIKE`（`search/index.py:13`）命中完整发件地址，`match_contexts`、游标翻页与打开原信能力保留，OpenAPI 与 `generated/schema.ts` 同步。

coverage = 8/8

verdict: PASS

## Round 3 (2027-01-02T00:23:27+08:00)

reviewed_scope: a09fd748a5e7772e

### Findings

本轮无新增 finding。

### 结论

- 前轮 finding 复核（Round 3）：`t0284_code_f0001`（minor）仍为已消除状态，`src/frontend/src/components/MessageReader.tsx:139-168` 共享请求生命周期实现与 Round 2 一致，无回退；Round 2 无其他 finding。
- 交付变更核对：相对 `fa6c71c09a968135aa8e9c4c6ba329d1c918e903` 的 37 个代码/测试/文档/契约交付文件内容与 Round 2 一致（本轮变更仅 `docs/tasks/t0284_reader_image_toolbar/progress.md` 与 `task.md` 工作区记录）；`task.md` 8 条 AC 均保持 `- [x]`。
- `progress.md` 收尾报告复核：证据路径已改为逐条明确路径，`.scratch/e2e_t0284/` 下 `frontend_vitest.log`、`backend_targeted.log`、`backend_round2_search.log`、`checks.log`、`stub_e2e.log`、`message_navigation_reader_smoke.log`、`full_stack.log`、`api.log`、`worker.log`、`summary.md` 全部真实存在，无缺失引用；收尾描述与实现及既有验证证据一致。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大：`src/frontend/src/components/MessageReader.tsx` 474 行（本 task 净增约 60 行，超实现源码 400 行 minor 阈值）；`src/mail_core/api/mail.py` 1239 行（净增约 6 行，超实现源码 800 行 important 阈值，本 task 仅追加授权依据字段与调用）；`src/frontend/src/components/MessageReader.test.tsx` 1739 行与 `tests/e2e/full_stack.spec.ts` 1161 行超测试源码阈值；`src/frontend/src/components/reader_image_toolbar.test.tsx` 355 行、`tests/e2e/smoke.spec.ts` 404 行、`tests/e2e/reader_toolbar.spec.ts` 126 行未超阈值；`components.css` 2035 行但本 task 净减 2 行，不命中。
    - 复杂度：`MessageReader` 组件内嵌较多条件与三元分支，本 task 继续加入三态图标与菜单分支；未产出可观测缺陷，仅提示后续拆分。
    - 范围外观察：`docs/handoff.md` 仍保留旧 `MR12` 历史描述，属既有交接记录，不影响本 task 行为与当前 spec/blueprint。
- 总体判断：交付内容与 Round 2 一致且证据路径完整，8 条 AC 实现层均有真实代码与契约支撑，无未解决 critical / important，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:317-336` 仅在 `detail && !isPendingArchive && html && hasRemoteImageContent` 时于操作行渲染唯一 `MR16` 按钮（`reader-action`、17px 图标、与回复/转发同灰线），无横幅/常驻文字/箭头/蓝色高亮；`:356-358` 无 `MR12/MR13` 横幅分支；`use_reader_translation.ts:61-64` 与 `mailBody.ts:81-89,142-148` 以原始正文检测远程图片，纯文本与仅内嵌图不显示按钮；按钮不在 `MessageTools` 折叠组内，窄屏可直接操作。
- AC-0002：TICK-VALID，re_verified。`mail_core/mail/application/remote_images.py:74-101` 与 `api/mail.py:766-780` 统一授权判定并返回有效授权及单封/发件人依据；`MessageReader.tsx:133-138,320-336` 按 `remoteSenderAllowed` 优先推导叠图/普通图/带斜线图与 `title`/`aria-label`，`:356-358` 菜单状态同步，触发按钮原位不动；`use_reader_translation.ts:61-64` 使译文切换不改变按钮；`SettingsModal.tsx:93-101` 撤销发件人后取消并清空 `detail` 缓存，刷新/切信重取后与服务端真值一致。
- AC-0003：TICK-VALID，re_verified。`MessageReader.tsx:330-336` 打开菜单只切换 popover，不发起请求；`:344-355` 提供「仅加载本封图片」与受 `can_allow_sender` 约束的「始终允许此发件人」；`:301-316` 支持 ArrowUp/Down/Home/End，`usePopover.ts:215-225,269-275` 提供初始焦点与 Escape/outside 焦点恢复；`:143-155` 以 `allowImagesPendingRef` 防重入、菜单项 `disabled` 同步禁用，失败保留原状态并仅在当前邮件写 `role="alert"`（`:378`），成功按 `targetId` 更新缓存，迟到/切信由 `controller.signal.aborted` 与 `selectedKey` 守卫隔离；`api/mail.py:766-780` 在无法规范化发件地址时 `can_allow_sender=false`。
- AC-0004：TICK-VALID，re_verified。`mailBody.ts:159` 维持 `img-src 'self' data: cid:` CSP，拦截态无代理链接；`api/mail.py:779` 仅在有效授权时返回映射，`mailBody.ts:58-80,142-148` 重写 `src`/背景图为代理；`api/mail.py:1215-1216` 代理每次请求调用 `is_remote_images_allowed` 实时复核，`remote_images.py:67-71,98-101` 以 `message_allowed or sender_allowed` 计算有效授权，撤销发件人后单封放行仍可加载、其余及旧链接 403；`tests/mail_core/test_remote_images_allowlists.py:148-189`、`test_remote_image_proxy.py:471-522`、`test_remote_images_api.py` 覆盖四组合与撤销真值表。
- AC-0005：TICK-VALID，re_verified。`correspondence.tsx:26-30,51-57` 会话查询按 `id` 独立缓存并传 `signal`，仅 `messages.isSuccess && history.length > 0`（过滤当前 id）时渲染切换按钮（`:77-78`），空结果/仅当前/未确认 pending 均无按钮；`api/outgoing.py:276-284` 与 `mail/application/correspondence.py:110-148` 按同账号关联关系统计，同址独立通知不连接；`:61` 查询失败保留原信并显示 `role="alert"`；`MessageReader.tsx:372` 以 `key={selected.id}` 重挂载隔离快速切信。
- AC-0006：TICK-VALID，re_verified。`store/mailStore.ts:129` 默认 `threadEnabled: true`，`correspondence.tsx:57-66` 历史排除当前邮件且原信由 `MessageReader` 单独渲染一次；`:58,77-78` 按钮按 `thread` 显示「单封模式」/「查看会话」并双向切换；单封模式切独立邮件时无历史按钮但 `threadEnabled` 保留，切到另一组会话 `hasHistory` 重新为真可恢复；切换只改 store 布尔值，不重排列表或改变 `selectedKey`，回复/转发/标记取当前 `selected.id`。
- AC-0007：TICK-VALID，re_verified。`MessageReader.tsx:361-402` 移除「账户信息」折叠区与发件人省略号菜单，保留发件人、收件人、抄送、可信收件别名；`:62-74,362-363` 汇总 `toAddresses` 与 `to` 文本地址并仅在账号不在收件地址集合时于 `MR07` 内渲染 `收件账号：`；合法地址继续经 `CopyAddress`/`RecipientList` 复制；`design-system/components.css:1378-1419` 地址容器与复制文本设置 `flex-wrap`、`min-width:0`、`max-width:100%`、`white-space:normal` 与 `overflow-wrap:anywhere`，长地址完整换行。
- AC-0008：TICK-VALID，re_verified。`MessageReader.tsx`、`mailStore.ts`、`App.tsx`、`MessageList.tsx`、`use_mail_list_queries.ts`、`mailCore.ts` 已移除发件人省略号菜单与 `quickSender`/`exactSender` 全链路，`MessageTools` 无「查看该地址的来信」入口；后端删除 `exact_sender` 参数（`api/mail.py:626-684`、`application/search.py:107-120`、`search/index.py:244-299`），普通搜索仍经 `from_text ILIKE`（`search/index.py:13`）命中完整发件地址，`match_contexts`、游标翻页与打开原信能力保留，OpenAPI 与 `generated/schema.ts` 同步。

coverage = 8/8

verdict: PASS
