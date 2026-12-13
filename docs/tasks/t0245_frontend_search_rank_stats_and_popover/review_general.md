# Task review t0245（reviewer_focus: 通用）

- task：`t0245_frontend_search_rank_stats_and_popover`
- spec：`docs/tasks/t0245_frontend_search_rank_stats_and_popover/task.md`
- diff_anchor：`24c1723f1e93d10d7ed2388396259da56ac3e431`
- target：`git diff 24c1723f1e93d10d7ed2388396259da56ac3e431`
- round：1
- reviewed_at：2026-12-13T09:37:40+08:00

reviewed_scope: f9003963f02a5e4a

## Findings

### t0245_gen_f0001 - 邮件列表右键菜单关闭后焦点落到 body，未按无障碍契约归还

- 严重度：important
- 锚点：AC-0004「焦点按无障碍契约正确归还」
- 位置：`src/frontend/src/components/MessageList.tsx:313`（`contextPopover`）、`src/frontend/src/components/MessageList.tsx:655`（`PopoverSurface`）、`src/frontend/src/design-system/usePopover.ts:208`
- 问题：`contextPopover` 只传了 `virtualAnchor` 与 `initialFocus: 'first-menuitem'`，全仓没有任何地方给 `contextPopover.anchorRef` 赋值（`grep anchorRef` 仅命中 `usePopover` 内部与 `PopoverSurface` 的 `popoverRef` 转发）。`usePopover.hide(true)` 的唯一焦点归还是 `anchorRef.current?.focus()`，于是：
    1. 右键打开菜单（`onContextMenu`）→ `initialFocus` 的 rAF 把焦点移入首个 `role="menuitem"`；
    2. 按 `Escape`（`useDismissLayer` 的 `onEscape: () => hide(true)`）或点击任一菜单项（`setContextMenu(null)`）→ 被聚焦的按钮被卸载，浏览器把 `document.activeElement` 置为 `body`；
    3. 结果：键盘用户丢失列表位置，下一次 `Tab` 从文档开头重新开始。改动前焦点从未进入菜单（停留在 `<article tabIndex={0}>` 邮件行），所以这是本次引入的回归，且新 prop `initialFocus: 'first-menuitem'` 是唯一成因。
- 建议：在 `onContextMenu` 里记录 `e.currentTarget`（邮件行 `article`）到本地 ref，并把它作为 `contextPopover.anchorRef`（或新增 `initialFocus` 之外的最小焦点归还路径），使 `hide(true)` 把焦点还给被右键的邮件行；同时补一条「右键 → Escape → `document.activeElement` 回到该行」的用例。

### t0245_gen_f0002 - 反扇出重构后遗留两个无生产引用的死导出

- 严重度：minor
- 锚点：行为缺陷（可维护性；spec 范围要求删除客户端三态求和代码）
- 位置：`src/frontend/src/components/sidebar/sidebarUtils.ts:84`（`fetchAccountFolders`）、`src/frontend/src/lib/mailDate.ts:10`（`compareMailDates`）
- 问题：`fetchAccountFolders` 正是本次要删除的「单账号 folder-stats + 客户端 inbox 三态求和」辅助函数，`Sidebar.tsx` 已不再 import，全仓除定义外零引用；`compareMailDates` 是本次要删除的客户端日期二次排序比较器，`MessageList.tsx` 已移除调用，现在只剩 `src/frontend/src/lib/mailDate.test.ts` 在测。两者都是本次变更的直接遗留，且保留下来会被后续开发者重新接回 fan-out / 客户端重排。
- 建议：删除 `fetchAccountFolders` 及其专属 import；删除 `compareMailDates` 与对应测试段（`parseMailDate` 仍被 `listDate.ts` 使用，保留）。

### t0245_gen_f0003 - 侧栏与列表页仍各发一次等效的重型全量统计请求

- 严重度：minor
- 锚点：行为缺陷（重复计算，非错误结果）
- 位置：`src/frontend/src/components/Sidebar.tsx:197`、`src/frontend/src/components/MessageList.tsx:163`（`folderStatsQuery`）
- 问题：`Sidebar` 用 queryKey `['mail-core','stats',ids]` 请求 `GET /api/mail/stats?folder_role=inbox&include_folders=true`，`MessageList` 用 queryKey `['mail-core','folder-stats','all','inbox','']` 请求同一个 URL（同样 `include_folders=true`）。两键不同，react-query 无法合并，同一次页面加载后端要执行两遍 `list_folder_stats_by_accounts`（全账号 Folder+FolderStats 扫描）；每次 `invalidateMailStatsQueries()`（如标已读）也会同时触发两份重型聚合。改动前 `Sidebar` 走的是不含 `include_folders` 的轻请求，本次把其中一份升级成重请求，重复成本因此翻倍。结果计数仍正确，属性能/收敛度问题。
- 建议：让两个消费者共享同一个 queryKey（例如 `MessageList` 直接读 `Sidebar` 的 `statsForAccounts` 缓存，或抽出统一的「全局统计」query），真正落到 spec 描述的「单请求统计」。

### t0245_gen_f0004 - 外部点击也被层级栈顶门控：多个同时打开的侧栏搜索一次点击只关一个

- 严重度：minor
- 锚点：行为缺陷（相对旧实现的收起语义变化，spec 非范围要求侧栏局部搜索交互不变）
- 位置：`src/frontend/src/design-system/useDismissLayer.ts:52`（`if (!isTop()) return`）、`src/frontend/src/components/sidebar/sidebarUtils.ts:190`
- 问题：`handlePointerDown` 对 `pointerdown` 也做了 `isTop()` 门控。`openGroupSearchIds` 是数组、允许「多组同时打开」，master 搜索也可同时打开；此时点击列表区，只有最顶层（最后打开）的那个搜索框会收起，其余仍保持打开，需要再点一次。改动前每个 `useScopedSearchDismiss` 各自挂在 `document` 的 `pointerdown` 上，一次外部点击会关闭全部打开的搜索框。`Sidebar.test.tsx:384` 只测了单搜索框场景，未覆盖该变化。
- 建议：把 `isTop()` 门控限定在 `keydown`（Escape 确实需要逐层），`pointerdown` 允许所有非模态层各自判定外部点击；或明确接受新语义并在测试与 spec 中固化「外部点击逐层收起」。

### t0245_gen_f0005 - `SettingsModal` 仍按旧的 byAccount 形状写统计缓存

- 严重度：minor
- 锚点：行为缺陷（潜在形状错配，当前空 Map 不触发）
- 位置：`src/frontend/src/components/SettingsModal.tsx:330`
- 问题：`qc.setQueryData(queryKeys.stats, { totalUnread: 0, byAccount: new Map<string, number | null>() })` 仍是旧形状；`SidebarStatsCache.byAccount` 已改为 `Map<string, { unread: number | null; exempt: boolean }>` 且 `queries.ts:351` 的 `setQueriesData` 按前缀写入该结构。`setQueryData` 泛型宽松，`tsc -b` 未报错，所以旧形状可以继续编译，一旦该缓存被读取或混入非空条目就会得到 `undefined` 的 `unread`。
- 建议：改成 `new Map<string, { unread: number | null; exempt: boolean }>()`，或直接改为 `{ totalUnread: 0, byAccount: new Map() }` 并给 `setQueryData` 显式类型参数，让下次形状变更由类型系统兜住。

### t0245_gen_f0006 - pointerdown 注入的一次性 click 监听不再随层级生命周期清理

- 严重度：minor
- 锚点：行为缺陷（监听器残留，低频）
- 位置：`src/frontend/src/components/sidebar/sidebarUtils.ts:200`
- 问题：`onPointerDown` 内 `document.addEventListener('click', handleDeferredNavClick, true)` 靠「下一次 click」自删。旧实现把这个监听器的移除放在 effect cleanup（`document.removeEventListener('click', handleDeferredNavClick, true)`），新实现把它搬进回调后，`useDismissLayer` 的 cleanup 无从获知该监听器：若 pointerdown 之后没有 click（拖拽、pointercancel、右键取消），监听器会带着旧的 `containerRef`/`onClose` 存活到之后任意一次点击，此时可能延迟触发一次本不该发生的 `onClose(false)`，且保持对已卸载组件的引用。
- 建议：把该一次性监听的句柄提升到 `useScopedSearchDismiss` 的 effect 作用域（或在 `onPointerDown` 里同时注册 pointerup/pointercancel 兜底移除），由 cleanup 统一解除。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：无（Round 1）
- 本轮新发现：6 条（important 1、minor 5）
- 未进表的提示：
    - `src/frontend/src/lib/mailBody.ts` 的兜底分类仍是「扫描全部元素 + 任一浅色优先」，后端 `src/mail_core/blobs/archive.py:137` 是「前 8KB 首个背景色」，两者的**公式与阈值已统一为 Rec.709 / 0.32**，但遍历/优先级不同。spec 明确「后端 hint 权威、前端仅在无 hint 时用同一公式兜底」，因此不计 finding，仅记录该残余差异。
    - `MessageList.test.tsx` 中仍有只断言 `u.includes('/folder-stats')` 的旧桩分支（如 dedup 用例）已不会被触发，属无主 mock 分支，清理即可。
    - 规模：`MessageList.tsx` 单文件仍较大、`Sidebar.tsx` 因本次改造继续承载统计/搜索/拖拽/菜单多职责，非本 task 阻断项。
- 总体判断：搜索相关度保序、单请求统计预热、深浅色单一公式三条主线实现与测试到位，但右键菜单焦点归还（AC-0004）未实现且被勾选，属未解决 important，判定 FAIL。
- 系统性 follow-up：无（`fetchAccountFolders` / `compareMailDates` 死代码与缓存形状问题均在本 task diff 内，直接在本 task 修即可）

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageList.tsx:283` 已移除 `compareMailDates` 排序，`raw` 直接按 `pages → items` 顺序去重拼接；`MessageList.test.tsx` 新增用例把第 1 页设为 2026-01-01、第 2 页设为 2026-12-01 并断言 `['p1','p2']`，旧实现（日期倒序）该断言必失败；`npx vitest run src/components/MessageList.test.tsx` 通过。
- AC-0002：TICK-VALID，re_verified。`Sidebar.tsx:197-219` 单次 `fetchGlobalStats(signal, undefined,'inbox',true)` 并预热 `['mail-core','account-folders',id]`（`AccountFolders.tsx:25` 同键直接命中）；`fault_exempt` 由 `queries.py:604-615` 计算并经 `api/mail.py:519` 透传；`Sidebar.test.tsx`「preheats folder stats with one include_folders request」「uses the server fault_exempt flag」与 `MessageList.test.tsx:440` 断言 `stats` 仅 1 次且无 `/folder-stats`；`python scripts/export_openapi.py --check` 与 `npm run openapi:check` 均通过，说明契约与后端模型同步。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/lib/mailBody.ts:88-113` 用 Rec.709 `0.2126/0.7152/0.0722`、阈值 `0.32`，与 `src/mail_core/blobs/archive.py:167-168` 逐字一致，旧 Rec.601 多分支已删；`mailBody.test.ts` 新增 `#999999` / `rgb(128,128,128)` → light、`#4a4a4a` → dark 断言通过；`prepareMailHtml` 仍优先消费后端 `color_scheme_hint`。
- AC-0004：TICK-VOID，re_verified。`useDismissLayer` 的 Escape 栈顶门控与 `SidebarGroupSection`/`Sidebar` 的触发器焦点归还成立（`usePopover.test.tsx` 顶层用例通过），但邮件列表右键菜单 `contextPopover.anchorRef` 从未赋值，Escape/选项点击后焦点落在 `document.body`，不满足 AC-0004 的「焦点按无障碍契约正确归还」，且无任何用例覆盖该路径（见 t0245_gen_f0001）。
- AC-0005：TICK-VALID，trust_prior。已本地复跑 `npx vitest run`（62 文件 / 705 用例通过）、`npx tsc -b`、`npx vite build`、`npx oxlint --deny-warnings`、`npm run openapi:check`、`npm run css:check` 全部通过；Playwright E2E（含 360px 几何门禁）依赖完整容器栈，受本轮禁跑 PG/容器的约束未能独立复验，依赖实施侧 E2E 通过记录。

coverage = re_verified / 总 AC 数 = 4 / 5

verdict: FAIL

## Round 2 (2026-12-13T09:49:46+08:00)

reviewed_scope: fa27c74fbe8cf0bd

### 前轮 finding 复核

- t0245_gen_f0001（important）：已消除。`src/frontend/src/components/MessageList.tsx:610` 在 `onContextMenu` 内 `contextPopover.anchorRef.current = e.currentTarget` 绑定邮件行，所有关闭路径（Escape 走 `usePopover` 的 `onEscape: () => hide(true)`、菜单项点击走 `handleToggleRead/Flag/Trash` 与「打开」项里的 `contextPopover.hide(true)`）都会执行 `anchorRef.current?.focus()`；`MessageList.test.tsx:636/649/659` 新增断言：打开后 `document.activeElement` 为 `menuitem`、Escape 后与点击「标记旗标」后均为 `firstRow`。`npx vitest run` 703 用例全通过，该路径不再是空实现。
- t0245_gen_f0002（minor）：已消除。`fetchAccountFolders` 与 `compareMailDates` 已从 `sidebarUtils.ts` / `mailDate.ts` 删除，`mailDate.test.ts` 同步移除其专属用例；`rg compareMailDates|fetchAccountFolders src/frontend/src` 零命中（`deadExports.test.ts` 亦通过）。
- t0245_gen_f0003（minor）：已消除。新增 `src/frontend/src/api/globalStats.ts` 的 `globalFolderStatsQueryOptions` / `globalFolderStatsQueryKey`（`[...statsForAccounts(ids), 'folders', role]`，ids 经排序），`Sidebar.tsx:196` 与 `MessageList.tsx:169` 共用同一 queryKey 与 queryFn，默认收件箱视图只发一次 `include_folders=true` 聚合；`SettingsModal.test.tsx` 的 add-account 用例仍断言 `total_unread` 为 2，说明缓存键与数据一致。
- t0245_gen_f0004（minor）：已消除。`useDismissLayer.ts` 的 `handlePointerDown` 已删除 `isTop()` 门控（仅 `handleKeyDown` 保留），并新增 `Sidebar.test.tsx:336`「closes every open sidebar search on a single outside pointerdown」用例：同时打开两个分组搜索后一次 `pointerdown` 全部收起，实现与用例都能在旧实现上失败。
- t0245_gen_f0005（minor）：已消除。`SettingsModal.tsx:330` 改写为原始 `GlobalStatsOut` 形状（`total_unread/total_count/accounts/folder_stats_by_account`），与 `queries.ts` 的 `CachedGlobalStats`、`SettingsModal.test.tsx:663` 断言一致，不再持有 `Map<string, number|null>` 旧形状。
- t0245_gen_f0006（minor）：已消除。`sidebarUtils.ts` 用 `deferredClickRef` 持有一次性 click 监听，并在 `useEffect(() => () => {...}, [])` 的 unmount cleanup 中 `removeEventListener`，同时在新注册前先清旧句柄，不再出现跨组件生命周期的监听残留。

### 本轮新发现

#### t0245_gen_f0007 - 右键菜单的来源行成为 dismiss 豁免区，点击该行不收起菜单

- 严重度：minor
- 锚点：行为缺陷（点击菜单外部区域时菜单不收起；未达崩溃/数据损失）
- 位置：`src/frontend/src/components/MessageList.tsx:610`、`src/frontend/src/design-system/usePopover.ts:226`
- 问题：`anchorRef` 现在指向邮件行，而 `usePopover` 无条件把它放进 `useDismissLayer` 的 `anchorRefs`。复现：右键邮件 A 打开菜单 → 左键单击同一行（或该行内的勾选框）→ `containsNode(anchorRef, target)` 命中，dismiss 层直接 `return`；同时 `openMessage`（`MessageList.tsx:379`）不清理 `contextMenu`，菜单保持悬浮在列表上方，直到下一次点击其它区域。其它 adopters 不存在该问题是因为它们的锚点是带 toggle 语义的触发按钮（分组菜单、新建分组），而邮件行的 click 只负责打开邮件。
- 建议：把「焦点归还锚点」与「dismiss 豁免锚点」拆开（例如 `usePopover` 传 `anchorRefs: virtualAnchor ? [] : [anchorRef]`），或在来源行 click 时调用 `contextPopover.hide(false)`。

#### t0245_gen_f0008 - A19 统计刷新用例改为只校验缓存键，丢掉了数据层断言

- 严重度：minor
- 锚点：测试可信（断言弱化，但同形覆盖仍在别处）
- 位置：`src/frontend/src/components/Sidebar.test.tsx:907`
- 问题：旧断言 `byAccount.get('acc-1') === 2` 被删除，改为只断言最新 stats query 的 digest `queryKey[2] === 'acc-1'`。缓存键随账号集变化这一主旨仍被覆盖（实现层由 `globalFolderStatsQueryKey` 保证），但「新集合返回的数值」不再校验；`SettingsModal.test.tsx` 的 add-account 用例保留了 `total_unread === 2`，故不构成 AC-0002 的覆盖漏洞。
- 建议：在新形状下补回 `expect(data.accounts.find((a) => a.account_id === 'acc-1')?.unread_count).toBe(2)`。

### 结论（本轮）

- 本轮新发现：2 条，均为 minor（f0007 交互边角、f0008 测试断言收紧建议）。
- 未进表的提示：
    - `SettingsModal.test.tsx` 新增的 `expect(addedStats?.total_unread).toBe(2)` 顶格 0 缩进，`oxlint` 不检查缩进，建议格式化。
    - `Sidebar.test.tsx` 中 `mockApi` 的 `missingInboxAcc1` / `failAcc1Stats` 等选项在旧用例删除后部分已无调用者，属测试桩冗余。
    - 重命名分组浮层的 Escape 焦点归还（`SidebarGroupSection.tsx` 的 `onCloseEditing(true)`）无专门用例，但 `Sidebar.test.tsx:1136` 的分组菜单 Escape 用例覆盖了同一 `groupMenuTrigger` ref；属「可再补 case」，不计 finding。
    - `Sidebar.tsx:198` 的 `select` 闭包每次渲染重建，`selectSidebarStats` 随之重算（规模为账号数，成本可忽略）；仅记录，不要求改。
- 总体判断：Round 1 的唯一 blocker 与 5 条 minor 全部按 diff 核实已修，本轮无 critical / important，AC 全部 TICK-VALID，可 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageList.tsx:289` 仅保留乐观筛选、无日期排序；`MessageList.test.tsx` 跨页用例（第 1 页 2026-01-01、第 2 页 2026-12-01）断言顺序 `['p1','p2']` 并通过；本轮复跑 `npx vitest run` 703 用例全绿。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/api/globalStats.ts` 让侧栏与全部账号列表共用同一 `include_folders=true` 聚合与 `['mail-core','account-folders',id]` 预热；`Sidebar.test.tsx:928` 断言仅 1 次 stats 请求且零 `/folder-stats`，`MessageList.test.tsx:441` 同向断言，`fault_exempt` 来自 `queries.py:604-615`；`export_openapi.py --check` 与 `openapi:check` 均通过。
- AC-0003：TICK-VALID，re_verified。`mailBody.ts` 的 Rec.709 `0.2126/0.7152/0.0722` 与阈值 `0.32` 和 `src/mail_core/blobs/archive.py:167-168` 一致，`mailBody.test.ts` 的 `#999999`/`rgb(128,128,128)`→light、`#4a4a4a`→dark 用例通过，`color_scheme_hint` 优先路径未改。
- AC-0004：TICK-VALID，re_verified。右键菜单经 `PopoverSurface` + 受控 `usePopover`，`MessageList.test.tsx:636/649/659` 证明焦点入菜单后 Escape 与选项点击都回邮件行；`Sidebar.test.tsx:1136` 证明分组菜单 Escape 回归触发器；`usePopover.test.tsx` 新增「只关栈顶、再关下一层」用例；`SettingsModal.tsx:215` 的 `!event.defaultPrevented` 保证不级联关设置面板；翻转/夹取由 `computePopoverPlacement` 既有断言覆盖。
- AC-0005：TICK-VALID，trust_prior。本地复跑 `npx vitest run`（62 文件 / 703 用例）、`npx tsc -b`、`npx vite build`、`npx oxlint --deny-warnings`、`npm run openapi:check`、`npm run css:check`、`python scripts/export_openapi.py --check` 全部通过；Playwright E2E（含 360px 几何门禁）依赖完整容器栈，受本轮禁跑 PG/容器约束未独立复验，依赖实施侧 E2E 通过记录。

coverage = re_verified / 总 AC 数 = 4 / 5

verdict: PASS

## Round 3 (2026-12-13T09:54:29+08:00)

reviewed_scope: 0092fdfcb4256fae

### 前轮 finding 复核

- t0245_gen_f0007（minor）：已消除。`src/frontend/src/design-system/usePopover.ts:226` 改为 `anchorRefs: virtualAnchor ? [] : [anchorRef]`——只有在使用指针锚点（`virtualAnchor`）的弹层才把 `anchorRef` 排除出 dismiss 豁免集，非指针锚点（`Select`、`Combobox`、阅读器图片菜单、侧栏分组菜单）行为不变。`src/frontend/src/components/MessageList.tsx:610` 仍保留 `anchorRef` 的焦点归还用途，Escape/菜单项关闭后焦点回邮件行的断言（`MessageList.test.tsx:649/659`）仍成立；`MessageList.test.tsx:664-670` 新增「右键打开 → 在来源行 pointerdown → click 来源行 → 菜单收起」场景，该场景在旧实现（来源行豁免 dismiss）下必然失败。全仓仅 `MessageList` 使用 `virtualAnchor`，无其它调用方受影响。
- t0245_gen_f0008（minor）：已消除。`src/frontend/src/components/Sidebar.test.tsx:905-908` 在新缓存形状下补回数据层断言 `accounts.find(({account_id:'acc-1'})).unread_count === 2`，并保留 `queryKey[2] === 'acc-1'` 的集合切换断言，两条断言互相独立；断言的取值对象与被断言键来自同一 query 记录，不依赖跨记录顺序猜测。

### 本轮新发现

本轮无新 finding。`usePopover` 的 `anchorRefs` 条件化只对带 `virtualAnchor` 的弹层生效（唯一调用方 `MessageList`），其余四个消费方仍按原语义把触发元素排除在外部点击之外；条件化后关闭链路（pointerdown → `hide(false)` → `onOpenChange(false)` → `setContextMenu(null)`，随后行 click 正常 `openMessage`）无重复关闭或焦点丢失问题，新增场景用例覆盖。附带复核：`Sidebar` 新建分组触发器在表单已打开时点击不关闭属本 task 之前既有行为（旧 `onPointerDown` 也把 `triggerEl` 视为 inside），不在本 diff 引入范围。

### 结论（本轮）

- 本轮新发现：0 条。
- 未进表的提示：
    - Round 2 已登记的 `SettingsModal.test.tsx` 新增断言 0 缩进、`Sidebar.test.tsx` 冗余 mock 选项、重命名分组浮层 Escape 无专属用例，三项均维持原状，不重复计入。
- 总体判断：Round 2 的两条 minor 按 diff 与新增用例核实已修，本轮无 critical / important，AC 全部 TICK-VALID，判定 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageList.tsx:293` 仅保留乐观筛选、无客户端日期排序；跨页相关性用例（第 1 页 2026-01-01、第 2 页 2026-12-01，期望 `['p1','p2']`）在 `npx vitest run`（62 文件 / 703 用例）中通过；打勾未撤回。
- AC-0002：TICK-VALID，re_verified。`api/globalStats.ts` 的共享 queryKey（`statsForAccounts` 排序 digest + `'folders'` + role）让侧栏与全部账号列表共用一次 `include_folders=true` 聚合，并预热 `['mail-core','account-folders',id]`；`Sidebar.test.tsx:928` 与 `MessageList.test.tsx:441` 各自断言 1 次 stats 请求、零 `/folder-stats`；服务端 `fault_exempt` / `total_count` 由 `export_openapi.py --check` 与 `openapi:check` 双向校验通过。
- AC-0003：TICK-VALID，re_verified。`mailBody.ts` 的 Rec.709 `0.2126/0.7152/0.0722` + 阈值 `0.32` 与 `src/mail_core/blobs/archive.py:167-168` 一致，`mailBody.test.ts` 的中性灰/深灰用例通过，`color_scheme_hint` 优先路径未改。
- AC-0004：TICK-VALID，re_verified。右键菜单、分组菜单、新建/重命名分组浮层与阅读器图片菜单共用 `usePopover` / `PopoverSurface` / `useDismissLayer`；`MessageList.test.tsx` 覆盖打开后焦点入菜单、Escape 与菜单项点击回邮件行、以及来源行外部点击收起；`Sidebar.test.tsx:1136` 覆盖分组菜单 Escape 回触发器；`usePopover.test.tsx` 覆盖只关栈顶再关下一层；`SettingsModal.tsx:215` 的 `!event.defaultPrevented` 防级联；翻转型几何断言仍由 `computePopoverPlacement` 用例覆盖。
- AC-0005：TICK-VALID，trust_prior。本轮复跑 `npx vitest run`（62 文件 / 703 用例）、`npx tsc -b`、`npx oxlint --deny-warnings`、`npx vite build`、`npm run openapi:check`、`npm run css:check`、`python scripts/export_openapi.py --check` 全部通过；Playwright E2E（含 360px 几何门禁）依赖完整容器栈，受本轮禁跑 PG/容器约束未独立复验，依赖实施侧 E2E 通过记录。

coverage = re_verified / 总 AC 数 = 4 / 5

verdict: PASS

## Round 4 (2026-12-13T09:57:51+08:00)

reviewed_scope: 0c8213b64bd6fc4d

### 本轮变更范围核对

相对 Round 3，工作区仅新增 `docs/tasks/t0249_alias_account_flow_cc_split/` 的契约与状态维护：`task.md`（84+/2-，补齐背景、范围、非范围、AC-0001~0003、可测试性与上下文区）、`progress.md`（3+/3-，`status: draft → todo`、`review_level: single`、追加 promoted 记录）。`t0245` 的 `progress.md` 增加 Round 3 处置记录（31+/9-，流程文件）。按 `git diff --numstat` 对账：本轮 934+/678- 减去上述三项后为 816+/664-，与 Round 3 扣除 `t0245/progress.md` 后的数值完全一致，确认其余 30 个代码 / 测试 / OpenAPI / spec / blueprint 文件均无增删行变化，即无代码或测试改动。

### 前轮 finding 复核

- t0245_gen_f0007（minor）：仍已消除，本轮无回归。`src/frontend/src/design-system/usePopover.ts:226` 的 `anchorRefs: virtualAnchor ? [] : [anchorRef]` 未变；`MessageList.test.tsx` 中「右键 → 来源行 pointerdown + click → 菜单收起」场景仍在且通过。
- t0245_gen_f0008（minor）：仍已消除，本轮无回归。`src/frontend/src/components/Sidebar.test.tsx:905-908` 的 `unread_count === 2` 数据断言与 `queryKey[2] === 'acc-1'` 断言均保留。
- Round 2 / Round 3 的 PASS 依据（代码、测试、OpenAPI、spec/blueprint）全部未变化，前轮 PASS 不失效。

### 本轮新发现

本轮无新 finding。t0249 的变更为纯任务契约/状态文档：AC-0001~0003 均未勾选（todo 阶段正确）、契约区非空、`依赖：t0244` 与 `冲突：无` 已声明；其目标文件（`src/mail_core/accounts/oauth_flow.py`、`src/mail_core/mail/application/accounts.py`、`src/mail_core/mail/domain/recipient_aliases.py`）与 t0245 本次改动路径零重叠，不构成对本分支的写入冲突。

### 结论（本轮）

- 本轮新发现：0 条。
- 未进表的提示：
    - t0249 的 `Finalization 时更新的 blueprint` 使用 `specs_index: not_applicable: 纯内部重构无对外契约变化` 这类非标准 token，属后续 task 文案细节，不影响 t0245，不构成 finding。
    - `docs/tasks/t0249_alias_account_flow_cc_split/` 已由 draft 变为 todo，其 `depends_on: t0244` 的完成状态不在本分支可见范围内，按链式队列规则由后续派审核对。
- 总体判断：本轮仅链式队列状态维护，无代码/测试变化，前轮 PASS 依据未削弱，AC 全部 TICK-VALID，判定 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageList.tsx` 无客户端日期排序（仅保留乐观筛选）；跨页相关度用例（第 1 页 2026-01-01、第 2 页 2026-12-01 → `['p1','p2']`）在本轮复跑的 `npx vitest run`（62 文件 / 703 用例）中通过；打勾未撤回。
- AC-0002：TICK-VALID，re_verified。`api/globalStats.ts` 的共享 queryKey（排序 digest + `'folders'` + role）使侧栏与全部账号列表共用一次 `include_folders=true` 聚合并预热 `['mail-core','account-folders',id]`；`Sidebar.test.tsx:928` 与 `MessageList.test.tsx:441` 各自断言 1 次 stats 请求、零 `/folder-stats`；服务端 `fault_exempt` / `total_count` 与契约一致（Round 3 已用 `export_openapi.py --check`、`openapi:check` 双向校验，本轮相关文件未变）。
- AC-0003：TICK-VALID，re_verified。`mailBody.ts` 的 Rec.709 `0.2126/0.7152/0.0722` + 阈值 `0.32` 与 `src/mail_core/blobs/archive.py:167-168` 一致；`mailBody.test.ts` 中性灰/深灰用例通过，`color_scheme_hint` 优先路径未改。
- AC-0004：TICK-VALID，re_verified。右键菜单、分组菜单、新建/重命名分组浮层与阅读器图片菜单共用 `usePopover` / `PopoverSurface` / `useDismissLayer`；`MessageList.test.tsx` 覆盖焦点入菜单、Escape 与菜单项点击回邮件行、来源行外部点击收起；`Sidebar.test.tsx:1136` 覆盖分组菜单 Escape 回触发器；`usePopover.test.tsx` 覆盖逐层关闭；`SettingsModal.tsx:215` 的 `!event.defaultPrevented` 防级联。
- AC-0005：TICK-VALID，trust_prior。本轮复跑 `npx vitest run`（62 文件 / 703 用例）、`npx tsc -b`、`npx oxlint --deny-warnings` 全部通过（`vite build`、`openapi:check`、`css:check`、`export_openapi.py --check` 于 Round 3 复跑通过，此后相关文件未变）；Playwright E2E（含 360px 几何门禁）依赖完整容器栈，受本轮禁跑 PG/容器约束未独立复验，依赖实施侧 E2E 通过记录。

coverage = re_verified / 总 AC 数 = 4 / 5

verdict: PASS

## Round 5 (2026-12-13T10:00:59+08:00)

reviewed_scope: 0092fdfcb4256fae

### 本轮变更范围核对（收尾指纹对齐）

- `docs/tasks/t0249_alias_account_flow_cc_split/` 已回到 Round 3 基线：`git diff --numstat 24c1723f… -- docs/tasks/t0249_alias_account_flow_cc_split/` 零输出，`git status --short` 该目录无任何条目，工作树不残留 t0249 的 task.md / progress.md 改动；t0249 的契约晋升已由主仓 main `aeb1b56d` 承载，不计入本 task 交付。
- 按 `git diff --numstat` 对账（排除本报告与流程文件 `t0245/progress.md`）：代码 / 测试 / OpenAPI / spec / blueprint 共 30 个文件为 816+/664-，与 Round 3 记录值完全一致；仅 `t0245/progress.md` 因 Round 3 / Round 4 处置记录增长至 44+/16-（流程文件，不入指纹口径）。即：业务交付内容与 Round 3 逐字节一致，指纹回到 `0092fdfcb4256fae`。

### 前轮 finding 复核

- t0245_gen_f0007（minor）：仍已消除，无回归。`src/frontend/src/design-system/usePopover.ts:226` 的 `anchorRefs: virtualAnchor ? [] : [anchorRef]` 未变，`MessageList.test.tsx` 的「右键 → 来源行 pointerdown + click → 菜单收起」场景通过。
- t0245_gen_f0008（minor）：仍已消除，无回归。`src/frontend/src/components/Sidebar.test.tsx:905-908` 的 `unread_count === 2` 数据断言与 `queryKey[2] === 'acc-1'` 断言均保留。
- Round 4 曾纳入的 t0249 文档变更已从本分支撤销，Round 2 / Round 3 的 PASS 依据（代码、测试、OpenAPI、spec/blueprint）未受影响。

### 本轮新发现

本轮无新 finding。工作树相对 `0092fdfcb4256fae` 与 Round 3 审查内容一致，未出现新的代码、测试或契约改动。

### 结论（本轮）

- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：仅收尾指纹对齐，交付内容与 Round 3 一致，无 critical / important，AC 全部 TICK-VALID，判定 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`MessageList.tsx` 无客户端日期排序（仅保留乐观筛选）；跨页相关度用例（第 1 页 2026-01-01、第 2 页 2026-12-01 → `['p1','p2']`）在本轮复跑的 `npx vitest run`（62 文件 / 703 用例）中通过；打勾未撤回。
- AC-0002：TICK-VALID，re_verified。`api/globalStats.ts` 的共享 queryKey（排序 digest + `'folders'` + role）使侧栏与全部账号列表共用一次 `include_folders=true` 聚合并预热 `['mail-core','account-folders',id]`；`Sidebar.test.tsx:928` 与 `MessageList.test.tsx:441` 各自断言 1 次 stats 请求、零 `/folder-stats`；服务端 `fault_exempt` / `total_count` 契约在 Round 3 已由 `export_openapi.py --check`、`openapi:check` 双向校验，本轮相关文件未变。
- AC-0003：TICK-VALID，re_verified。`mailBody.ts` 的 Rec.709 `0.2126/0.7152/0.0722` + 阈值 `0.32` 与 `src/mail_core/blobs/archive.py:167-168` 一致；`mailBody.test.ts` 中性灰/深灰用例通过，`color_scheme_hint` 优先路径未改。
- AC-0004：TICK-VALID，re_verified。右键菜单、分组菜单、新建/重命名分组浮层与阅读器图片菜单共用 `usePopover` / `PopoverSurface` / `useDismissLayer`；`MessageList.test.tsx` 覆盖焦点入菜单、Escape 与菜单项点击回邮件行、来源行外部点击收起；`Sidebar.test.tsx:1136` 覆盖分组菜单 Escape 回触发器；`usePopover.test.tsx` 覆盖逐层关闭；`SettingsModal.tsx:215` 的 `!event.defaultPrevented` 防级联。
- AC-0005：TICK-VALID，trust_prior。本轮复跑 `npx vitest run`（62 文件 / 703 用例）、`npx tsc -b`、`npx oxlint --deny-warnings` 全部通过（`vite build`、`openapi:check`、`css:check`、`export_openapi.py --check` 于 Round 3 复跑通过，此后相关文件逐字节未变）；Playwright E2E（含 360px 几何门禁）依赖完整容器栈，受本轮禁跑 PG/容器约束未独立复验，依赖实施侧 E2E 通过记录。

coverage = re_verified / 总 AC 数 = 4 / 5

verdict: PASS
