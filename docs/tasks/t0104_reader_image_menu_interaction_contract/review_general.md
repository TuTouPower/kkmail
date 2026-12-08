# Task review t104（reviewer_focus: 通用）

- task：`t104_reader_image_menu_interaction_contract`
- spec：`docs/tasks/t104_reader_image_menu_interaction_contract/task.md`
- diff_anchor：`730382c9a3c9d8e27b59c546aee727697e84a307`
- target：`git diff 730382c9a3c9d8e27b59c546aee727697e84a307`
- round：1
- reviewed_at：2026-11-30T04:42:16+08:00

reviewed_scope: 20d68a7e827f2285

## Findings

### t0104_gen_f0001 - 共享原语返回值导致前端 lint 门禁由绿转红

- 严重度：important
- 锚点：行为缺陷 —— `npm run lint`（`oxlint --deny-warnings`）是项目前端质量门禁（`docs/blueprint/testing.md:161`、`docs/blueprint/testing.md:314`，基线状态记为 0 warnings），本次交付在该命令下产生 1 error + 4 warnings，门禁不可通过；`progress.md` 验收段列出 `npm test`/`tsc -b`/`build`/E2E 却未列 lint，属红灯未归因。
- 位置：`src/frontend/src/components/MessageReader.tsx:326`、`src/frontend/src/components/MessageReader.tsx:758`、`src/frontend/src/design-system/useMenu.test.tsx:13`、`src/frontend/src/design-system/useMenu.test.tsx:16`、`src/frontend/src/design-system/useMenu.test.tsx:18`
- 问题：实测 `npm run lint` 输出：`MessageReader.tsx:326` `react-hooks(exhaustive-deps)` error（effect 使用 `imageMenu` 却只声明 `[selectedKey]`）；`MessageReader.tsx:758` 与 `useMenu.test.tsx:16,18` `react(refs)` warning（经对象属性访问 ref：`imageMenu.triggerRef`、`captured.menuRef`）；`useMenu.test.tsx:13` `react(globals)` warning（模块级 `captured` 在渲染期被重新赋值）。对照基线：`MessageReader.tsx` 原使用 `setImageMenuOpen(false)`（稳定 setter）无 exhaustive-deps 报错，`ref={imageMenuTriggerRef}` 无属性访问 warning；将两个文件基线版放入临时目录以同一 `.oxlintrc.json` 运行 oxlint 输出为空，证明诊断均由本次迁移引入。根因是 `useMenu` 每次渲染返回全新对象（`useMenu.ts:59`），令消费者无法在 effect 依赖中安全引用其成员。
- 建议：从根因修正原语契约——`useMenu` 返回稳定成员引用（把 `close`/`toggle` 与 ref 分别以稳定标识提供，或经 `useMemo` 固化返回对象），`MessageReader.tsx` 解构出稳定的 `close` 供 effect 使用并按规则列入依赖（`[selectedKey, close]`），JSX 以稳定 ref 变量而非 `imageMenu.triggerRef` 传递；`useMenu.test.tsx` 探针改为不触发 `react(globals)`/`react(refs)` 的写法，不以 `oxlint-disable` 掩盖。修复后重跑 `npm run lint` 并补入验收记录。

### t0104_gen_f0002 - AC-0005 打勾但声明的窄屏 E2E 几何断言未落地

- 严重度：important
- 锚点：AC-0005（浅色/深色/窄阅读宽度下提示条、箭头与菜单可读可点，无重叠或横向溢出）。契约区「可测试性声明」明确要求「窄屏重叠用 E2E 几何断言（复用 `reader_toolbar.spec.ts` 的 `assertNoOverlap` 模式）」；该验证在交付内容中不存在，打勾缺乏证据支撑。
- 位置：`tests/e2e/smoke.spec.ts:202`（唯一被改动的 E2E 用例）、`tests/e2e/reader_toolbar.spec.ts:32`、`docs/tasks/t104_reader_image_menu_interaction_contract/task.md` AC-0005
- 问题：diff 中 E2E 唯一改动是 `tests/e2e/smoke.spec.ts:209-218` 的二次点击/Escape/aria-expanded 断言，运行在默认视口，未设置窄视口、未断言提示条/箭头/菜单的矩形不相交或 iframe 无横向溢出。全仓 grep 确认 `assertNoOverlap` 仅在 `tests/e2e/reader_toolbar.spec.ts:32` 使用，断言对象是 `.reader-location` 与 `.reader-toolbar-actions`，与远程图片提示条无关；`layoutGeometry.ts` 的 360px helper 未被本 task 复用于提示条。`progress.md` 将「360px 工具栏几何门禁」列为 AC-0005 支撑证据，属错配。实现侧 CSS 改动仅删除 `.remote-image-info`，未触及窄屏/深浅色布局。
- 建议：按 testability 声明补一条 E2E——在 360px 视口打开含被拦截远程图片的邮件，用 `setNarrowViewport` + `assertNoOverlap` 断言提示条、`.remote-image-split` 与弹出菜单矩形不相交，并断言正文容器无横向溢出；浅色/深色各跑一遍或复用现有主题切换夹具。补齐后重新独立复验 AC-0005 打勾。

## 结论

- 前轮 finding 复核：无（Round 1）
- 本轮新发现：2 条
- 未进表的提示：无
- 总体判断：FAIL。存在 2 条 important blocking finding，且 AC-0005 为 `TICK-VOID`；其余 6 条 AC 经独立复验打勾成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageReader.test.tsx:682-685` 与 `tests/e2e/smoke.spec.ts:211-213` 断言二次点击后 `[role=menu]` 消失、`aria-expanded=false`、焦点回箭头；实跑 `vitest` 通过。
- AC-0002：TICK-VALID，re_verified。`useMenu.test.tsx:63-71` 验证 trigger 的 pointerdown 不被当作外部点击，`useMenu.test.tsx:73-85` 与 `MessageReader.test.tsx:696-702` 验证外部 pointerdown 与 Escape 关闭；`useMenu.ts:48` 守卫同时含 menu 与 trigger，无二次点击闪烁。
- AC-0003：TICK-VALID，re_verified。`MessageReader.tsx:739-742` 提示条带 `title`/`aria-label` 含「防追踪」，`?` 按钮已删；`MessageReader.test.tsx:668-672` 断言 `.remote-image-info` 为 null 且两属性含防追踪文案；`components.css` 已移除对应样式。
- AC-0004：TICK-VALID，re_verified。箭头与菜单项均为原生 `<button>`，Enter/Space 由浏览器原生 click 语义覆盖；`useMenu.ts:33-35` 开菜单聚焦首项，`useMenu.ts:24` 与 `useMenu.test.tsx:60,87` 验证 toggle 关闭/Escape 后焦点回箭头；`tests/e2e/smoke.spec.ts:207-218` 鼠标路径通过。
- AC-0005：TICK-VOID，re_verified。契约声明的窄屏几何断言（`assertNoOverlap` 模式）未针对提示条落地：`tests/e2e/smoke.spec.ts` 改动仅含 toggle 断言且为默认视口，`reader_toolbar.spec.ts:32` 断言对象是工具栏槽位，打勾证据不足。
- AC-0006：TICK-VALID，re_verified。提示条渲染条件 `html && !loadRemoteImages && hasRemoteImages(...)`（`MessageReader.tsx:738`）未变；纯文本（`body_type: 'text'`）、无远程图片（`MessageReader.test.tsx:732`）、已放行（`MessageReader.test.tsx:711`、`tests/e2e/smoke.spec.ts:222,245`）均有断言且不显示提示。
- AC-0007：TICK-VALID，re_verified。`MessageReader.test.tsx:1132-1148` 断言选中「始终加载此发件人的图片」触发 `/api/mail/senders/allow-remote-images` POST 且菜单关闭；白名单持久化复用 t066 既有后端测试，本次实跑 57 项组件测试全绿。

coverage = 7 / 7

verdict: FAIL

## Round 2 (2026-11-30T04:50:37+08:00)

### 本轮 finding

Round 2 零 finding。

### 前轮 finding 复核（以 diff 为准，不采信 progress.md 自述）

- t0104_gen_f0001（important，共享原语返回值导致 lint 门禁由绿转红）：已消除。`src/frontend/src/design-system/useMenu.ts:59` 以 `useMemo` 固化返回对象，`close`/`toggle` 经 `useCallback` 稳定；`src/frontend/src/components/MessageReader.tsx:180` 直接解构 `close: closeImageMenu`，`MessageReader.tsx:326-327` 将 `closeImageMenu` 列入 effect 依赖 `[selectedKey, closeImageMenu]`，JSX 传稳定 ref 变量（`MessageReader.tsx:753,763`）；`src/frontend/src/design-system/useMenu.test.tsx:12-18` 探针直接解构 `triggerRef`/`menuRef`，删除模块级 `captured` 的 render 期重赋值。独立复跑 `npm run lint`（`oxlint --deny-warnings`）退出码 0、零 warning；`npx tsc -b` 退出码 0；`npx vitest run src/design-system/useMenu.test.tsx src/components/MessageReader.test.tsx` 为 57 passed。
- t0104_gen_f0002（important，AC-0005 打勾缺窄屏几何断言）：已消除。`tests/e2e/reader_toolbar.spec.ts:36-68` 新增 360px 窄屏 light/dark 两遍用例：`assertNoOverlap(page, '.remote-image-notice-label', '.remote-image-split')` 断言 label 与 split 不相交；`assertNoHorizontalOverflow` 分别作用于 `.remote-image-notice` 与 `.message-paper` 断言无横向溢出；`boundingBox()` 断言菜单 x 与右边缘均在视口内，`menuitem.hover()` 后仍可见确认可点。修复合理：菜单为弹出层，与提示条本就重叠，断言对象应为 label 与 split、而非菜单与提示条，符合契约意图。独立复跑 `npm run test:e2e -- reader_toolbar.spec.ts`：3 passed（含新增两例）。

### 结论

- 本轮新发现：0 条（Round 2 零 finding）
- 未进表的提示：无
- 总体判断：PASS。前轮 2 条 important 均经 diff 与实测验证消除，本轮无新增 critical/important，7 条 AC 全部 TICK-VALID。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageReader.test.tsx:682-685` 与 `tests/e2e/smoke.spec.ts:211-213` 断言二次点击箭头后 `[role=menu]` 消失、`aria-expanded=false`、焦点回箭头；实跑 vitest 57 passed。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/design-system/useMenu.test.tsx:61-69` 验证 trigger 的 pointerdown 不被当作外部点击（菜单保持打开，无 close→reopen 闪烁）；`useMenu.test.tsx:71-85`、`MessageReader.test.tsx:696-702` 与 `tests/e2e/smoke.spec.ts:216-218` 验证外部 pointerdown 与 Escape 关闭；`useMenu.ts:46-50` 守卫同时含 menu 与 trigger。
- AC-0003：TICK-VALID，re_verified。`MessageReader.tsx:739-741` 提示条 `title`/`aria-label` 含「防追踪」且无 `?` 按钮；`MessageReader.test.tsx:668-672` 断言 `.remote-image-info` 为 null、两属性含防追踪；`components.css` 删除 `.remote-image-info` 规则。
- AC-0004：TICK-VALID，re_verified。箭头与菜单项均为原生 `<button>`，Enter/Space/触屏由原生 click 语义覆盖；`useMenu.ts:33-35` 开菜单聚焦首项，`useMenu.ts:22-25` 与 `useMenu.test.tsx:51-59,71-85` 验证 toggle 关闭与 Escape 后焦点回箭头。
- AC-0005：TICK-VALID，re_verified。本轮补齐并实测 `tests/e2e/reader_toolbar.spec.ts:36-68`：360px light/dark 两遍断言 label 与 split 不相交、`.remote-image-notice` 与 `.message-paper` 无横向溢出、菜单边界在视口内且 menuitem 可悬停可见；`npm run test:e2e -- reader_toolbar.spec.ts` 实测 3 passed。
- AC-0006：TICK-VALID，re_verified。`MessageReader.tsx:738` 渲染条件 `!loadRemoteImages && preparedMailHtml && hasRemoteImages(...)` 未变；`MessageReader.test.tsx:719-733` 验证仅内联/脚本剥离邮件不显示提示，`MessageReader.test.tsx:711` 与 `tests/e2e/smoke.spec.ts:222,245` 验证放行后与刷新后不显示提示。
- AC-0007：TICK-VALID，re_verified。`MessageReader.test.tsx:1132-1148` 断言点击「始终加载此发件人的图片」触发 `/api/mail/senders/allow-remote-images` POST 且菜单关闭；`MessageReader.tsx:214-235` 的 `handleAllowSenderImages` 调用后端并 `invalidateQueries(['detail'])`，本次仅把关闭动作替换为 `closeImageMenu()`，白名单持久化沿用 t066 既有后端测试、未改动。

coverage = 7 / 7

reviewed_scope: e2c9b80f657e16ce

verdict: PASS
