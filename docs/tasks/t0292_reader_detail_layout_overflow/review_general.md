# Task review t0292（reviewer_focus: 通用）

- task：`t0292_reader_detail_layout_overflow`
- spec：`docs/tasks/t0292_reader_detail_layout_overflow/task.md`
- diff_anchor：`ea956524daaf4b1a24a17930fbddc187843fc57a`
- target：`git diff ea956524daaf4b1a24a17930fbddc187843fc57a`
- round：1
- reviewed_at：2027-01-02T12:30:02+08:00

reviewed_scope: ac553ac36fce4cb4

## Findings

### t0292_gen_f0001 - 折叠态会话历史、回复错误提示随「更多操作」弹层卸载而消失

- 严重度：critical
- 锚点：AC-0002「菜单内每项仍按原状态与可用性执行」中的「会话切换」；同时违反非范围约束「不改变会话切换的业务语义」
- 位置：`src/frontend/src/components/MessageReader.tsx:385-400`、`src/frontend/src/components/message_tools.tsx:127-132`、`src/frontend/src/components/correspondence.tsx:59-88`、`src/frontend/src/design-system/PopoverSurface.tsx:36-37,84-99`
- 问题：折叠态把整个 `<Correspondence compact />` 作为 `MessageTools` 的 children 传入，而 `MessageTools` 仅在 `PopoverSurface` 内渲染 children（`message_tools.tsx:130-132`）；`PopoverSurface` 关闭时不挂载 children（生产路径 `AnimatePresence` 仅 `open` 时渲染，测试环境 `if (!open) return null`）。`Correspondence` 同时负责向 `extras` portal 会话历史与错误提示（`correspondence.tsx:62-67,87`）。因此窄屏下 `threadEnabled` 默认开启时会话历史根本不会显示；点击菜单内「查看会话/单封模式」后弹层关闭、组件立即卸载，历史仍不可见；`compose` 失败后 `setError` 写入的 `请先关闭当前写信窗口`/`读取原信失败` 等 `role="alert"` 也随卸载丢失。宽屏下 `Correspondence` 常驻，现有单测 `reader_image_toolbar.test.tsx:224-245` 也证明会话历史应常驻显示。新测试只断言会话切换入口可见，从未点击并断言历史，属于空壳动作未被验证。
- 建议：将会话历史/错误提示宿主与折叠菜单动作分离，例如在 `MessageReader` 中始终挂载一个紧凑态 `Correspondence` 的内容 portal（不放进 `PopoverSurface`），菜单内仅放动作按钮；并在 E2E 中增加窄屏点击会话切换/回复失败后菜单关闭仍能看到历史或错误提示的断言。

### t0292_gen_f0002 - 1440px 几何用例缺少详情就绪同步，出现未归因红灯

- 严重度：important
- 锚点：AC-0002 宽屏布局验证与测试可信（红灯未归因）
- 位置：`tests/e2e/reader_toolbar.spec.ts:11-12`、`tests/e2e/layoutGeometry.ts:32-39`
- 问题：改动删除了原测试在 `assertNoOverlap` 前等待详情相关动作（`回复`按钮）出现的同步。现在点击邮件行后立刻调用 `assertNoOverlap`，而 `assertNoOverlap` 先后两次独立 `boundingBox()`：详情请求返回时 `Correspondence`/翻译/图片等按钮才挂载，`.reader-toolbar-actions` 宽度变化，两次测量跨布局变更会误判 `.detail-subject overlaps .reader-toolbar-actions`。证据：`.scratch/e2e_t0292/reader_toolbar_stub.log` 在 12:19 记录 1440px 用例失败于该断言；`reader_toolbar.spec.ts` 修改时间 12:18:54，之后无代码/该测试改动，`.scratch/e2e_t0292/stub_e2e_all.log` 12:24 同一套件 42 项通过；`progress.md` 只说明基线 `usePopover` Escape 用例偶发失败，未归因也未记录这次失败。该红灯属于本 task 修改引入的竞态，不是已声明的基线问题。
- 建议：恢复详情就绪等待（例如等待 `[data-ui="MR07"]` 或 1440px 下等待回复按钮可见），或让 `assertNoOverlap` 在同一次 `page.evaluate` 内原子读取两个矩形；若确为基线级偶发，应在 `progress.md` 明确归因并补稳定化。

### t0292_gen_f0003 - t0284 窄屏用例标题与断言不符，且提前返回丢失菜单交互回归

- 严重度：minor
- 锚点：测试文档一致性与回归覆盖
- 位置：`tests/e2e/reader_toolbar.spec.ts:34,51-80`
- 问题：用例标题仍为「t0284 AC-0001/AC-0003: 远程图片图标与菜单在 360px ... 原位可用且不溢出」，但 360px 分支实际断言 `[data-ui="MR16"]` 数量为 0，只检查「更多操作」菜单中两个图片按钮可见，随后 `return`；原有的键盘打开菜单、ArrowDown、Escape 关闭与焦点恢复在 360px 已不再覆盖，标题会误导后续维护者以为窄屏仍验证 MR16 原位交互。
- 建议：重命名/拆分用例（宽屏保留 t0284 原流程；窄屏新增 t0292 紧凑菜单图片动作用例），或补齐紧凑菜单的键盘/Escape/焦点断言，避免用旧 AC 名称承载新语义。

### t0292_gen_f0004 - 全局移除地址复制按钮负 margin 波及设置页账号地址控件

- 严重度：minor
- 锚点：范围外样式观察（`docs/specs/mail_account_navigation_and_read_state.md` 阅读器地址行约定）
- 位置：`src/frontend/src/design-system/motion-surfaces.css:232-236`、`src/frontend/src/design-system/components.css:1821`
- 问题：`.copy-address-text` 为全局选择器，设置页账号地址 `CopyAddress`（`settings-copy-email`，`white-space:nowrap; overflow:hidden; text-overflow:ellipsis`）也使用它。原先 `padding:0 2px; margin:0 -2px` 相互抵消保持文字对齐；移除负 margin 后设置页账号地址文字右移 2px 且可用宽度少 4px，可能提前出现省略号。任务范围只涉及阅读器地址行，设置页这一视觉变化未被说明或验证。
- 建议：把取消负 margin 的作用域限定在 `.reader-address-line` / `.reader-address-row`（或为设置页保留原补偿），避免范围外样式回归；若有意全局变更则在 spec/progress 中记录。

## 结论

- 本轮新发现：4 条（1 critical、1 important、2 minor）
- 未进表的提示：`MessageReader.tsx:360-380` 的 `compactImageAction` 与 `imageAction` 重复维护同一组状态条件、文案和禁用逻辑，且 `role` 从 `menuitem` 变为 `note`，后续新增图片状态易分叉，建议抽共享动作定义；其他无。
- 总体判断：折叠态把 `Correspondence` 整体放入按需挂载的更多弹层，导致窄屏会话历史/错误反馈失效（AC-0002 打勾作废），且 1440px 布局 E2E 存在未归因红灯竞态，当前不能 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。核对 `src/frontend/src/components/MessageReader.tsx:414-422` 将发件人与收件人并入 `.reader-address-row`，`src/frontend/src/design-system/motion-surfaces.css:232-236` 去除导致末字符折行的负 margin；`tests/e2e/reader_toolbar.spec.ts:163-218` 在 1280/360 真实浏览器验证同行/换行、复制按钮单行 rect 与无横向溢出，`.scratch/e2e_t0292/stub_e2e_all.log` 通过。
- AC-0002：TICK-VOID，re_verified。动作集合已收入菜单（`MessageReader.tsx:360-400`），但折叠态 `Correspondence` 仅在更多弹层打开时挂载，会话历史与回复错误提示在弹层关闭后卸载，窄屏「会话切换」无可见效果；新增测试只验证入口可见未验证执行，不满足「每项按原状态与可用性执行」。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/design-system/useDismissLayer.ts:71-82` 在窗口 blur 且 activeElement 为已连接 iframe 时收起弹层，父文档 pointerdown 逻辑保留；`tests/e2e/reader_toolbar.spec.ts:220-269` 实点 iframe、`tests/e2e/full_stack.spec.ts:961-991` 实点纯文本正文均关闭菜单且菜单项执行已读切换，`usePopover.test.tsx` 覆盖触发开关/外部点击/Escape 焦点回归，证据日志通过。

coverage = 3 / 3

verdict: FAIL

## Round 2 (2027-01-02T12:43:00+08:00)

reviewed_scope: cdab26c35854b89a

## Findings

本轮无新 finding。

## 结论

- 前轮 finding 复核：
    - t0292_gen_f0001：已消除。`src/frontend/src/components/correspondence.tsx:30-92` 拆出 `CorrespondenceProvider`，常驻挂载并把会话历史与 `role="alert"` 错误提示通过 portal 输出到 `extras`，不再依赖 `MessageTools` 弹层打开；`src/frontend/src/components/MessageReader.tsx:396-403` 在折叠与非折叠路径均常驻 Provider，紧凑菜单仅放 `CorrespondenceControls compact` 动作。新增 `tests/e2e/reader_toolbar.spec.ts:234-340` 与 `tests/e2e/full_stack.spec.ts:961-1001` 实际点击紧凑菜单切换会话并断言弹层关闭后历史显示/隐藏，且回复失败后 `reply unavailable` 告警仍在；`.scratch/e2e_t0292/` 两份 E2E 日志通过。
    - t0292_gen_f0002：已消除。`tests/e2e/reader_toolbar.spec.ts:12-13,31-38` 在 360/1440 几何断言前等待 `MR07` 可见，1440 分支另等待回复按钮可见；稳定路由下会话查询返回空数组不改变工具栏宽度，几何测量已同步在详情就绪后；12:35 与 12:40 两次 E2E 运行均通过，无未归因红灯。
    - t0292_gen_f0003：已消除。`tests/e2e/reader_toolbar.spec.ts:41,43-56,68-74` 将 360px 用例更名并改为 t0292 紧凑菜单远程图片语义，补上键盘 Enter 打开、Escape 关闭与焦点恢复断言，1440px 保留 t0284 原用例与断言。
    - t0292_gen_f0004：已消除。`src/frontend/src/design-system/motion-surfaces.css:232-236` 恢复原始全局规则，`src/frontend/src/design-system/components.css:1438-1445` 仅在 `.reader-address-line .copy-address-text` 覆盖 `margin: 0`，设置页账号地址控件不再受影响。
- 本轮新发现：0 条
- 未进表的提示：`MessageReader.tsx:360-380` 的 `compactImageAction` 与 `imageAction` 仍重复维护状态条件、文案与禁用逻辑（前轮已提示，非本轮新增）；其他无。
- 总体判断：Round 1 的 1 条 critical、1 条 important、2 条 minor 均已按 diff 验证修复且无回归，AC-0001~AC-0003 均有代码与真实浏览器/全栈证据支撑，当前可 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:416-424` 将发件人与收件人放入同一 `.reader-address-row` 可换行容器，`src/frontend/src/design-system/components.css:1403-1418,1438-1445` 提供流式换行并仅对地址行复制按钮取消负 margin；`tests/e2e/reader_toolbar.spec.ts:177-232` 在 1280/360px 实测同排/换行、复制文本单行 rect 数与无横向溢出，`.scratch/e2e_t0292/reader_toolbar_stub.log`、`stub_e2e_all.log` 通过。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx:385-403` 折叠态仅渲染「更多操作」按钮并把 `CorrespondenceControls compact`、远程图片操作与其余动作收入菜单，宽屏保持原顺序且不重复；`src/frontend/src/components/correspondence.tsx:30-92` 常驻 Provider 保证菜单关闭后会话历史与回复错误提示仍可见可交互；`MessageReader.test.tsx:388-419`、`reader_toolbar.spec.ts:41-100,234-340`、`full_stack.spec.ts:961-1001` 覆盖动作集合、切换会话即时生效、回复失败告警与已读切换，日志通过。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/design-system/useDismissLayer.ts:71-86` 在窗口 blur 且 `document.activeElement` 为已连接 iframe 时收起弹层，原父文档 pointerdown/Escape 逻辑保留；`usePopover.test.tsx:134-152` 覆盖 iframe blur 收起，`tests/e2e/reader_toolbar.spec.ts:317-337` 实点 HTML 正文 iframe 关闭弹层，`tests/e2e/full_stack.spec.ts:996-1001` 真实运行态点击纯文本正文关闭弹层，日志通过。

coverage = 3 / 3

verdict: PASS
