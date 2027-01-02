# Task review t0295（reviewer_focus: 通用）

- task：`t0295_sidebar_local_folders_disclosure_and_code_icon`
- spec：`docs/tasks/t0295_sidebar_local_folders_disclosure_and_code_icon/task.md`
- diff_anchor：`6bb3c5b70b101ccfadbafe19e7933a3c12a47848`
- target：`git diff 6bb3c5b70b101ccfadbafe19e7933a3c12a47848`
- round：1
- reviewed_at：2027-01-02T15:07:27+08:00

reviewed_scope: 3b6abbb3836ce47a

## Findings

### t0295_gen_f0001 - 账号筛选失效清除挂在 Sidebar 挂载上，折叠侧栏禁用/删除账号与会话重置均不清理筛选与残留结果

- 严重度：important
- 锚点：AC-0005
- 位置：`src/frontend/src/components/Sidebar.tsx:115`、`src/frontend/src/components/Sidebar.tsx:119`、`src/frontend/src/App.tsx:152`、`src/frontend/src/App.tsx:197`、`src/frontend/src/components/SettingsModal.tsx:326`
- 问题：
    - 本地目录账号筛选只在 Sidebar 的 `selectedAccountId` 校验 effect 中清除（`Sidebar.tsx:119-124`）。桌面端侧栏折叠后 App 不渲染 Sidebar（`App.tsx:238` 的 `(!wide || !sidebarCollapsed)`），此时筛选过滤仍保持：设置页自带收起侧栏按钮（`SettingsModal.tsx:895-904`）可在筛选视图期间折叠侧栏，再删除该账号（`SettingsModal.tsx:322-330` 只清 `view.accountId`，不清 `outboxOpen/outboxAccountId/codesOpen/codesAccountId`）；外部或另一设备禁用账号同样走 SSE 只刷新账户列表。删账号不删除 `OutgoingMessage`（`src/mail_core/accounts/service.py:275`），且 `/api/outgoing`（`src/mail_core/api/outgoing.py:127`）不校验账号存在或启用，重新展开/离开设置后仍展示已删除或禁用账号的本地发件箱记录，筛选保留。
    - 会话失效走 `UNAUTHORIZED_EVENT` 与重新登录成功时，只清理验证码缓存（`App.tsx:152-156`、`App.tsx:197-204`），Zustand 内存里的 `outboxOpen/outboxAccountId/codesOpen/codesAccountId` 与按账号分键的发件箱缓存不清除；会话过期后在登录页重新登录（无整页刷新）仍回到旧账号过滤视图，未按 AC-0005「会话重置时清除/回退账号筛选」执行。
    - 新增测试只覆盖 Sidebar 已挂载时禁用账号清除筛选（`Sidebar.test.tsx`），未覆盖折叠侧栏删除/禁用和会话重置路径。
- 建议：把账号失效校验与会话重置清理提升到 App/会话层（监听账户列表变化、`UNAUTHORIZED_EVENT`、登录成功与账户删除动作），统一重置本地目录筛选、`outboxOpen/codesOpen` 并清除发件箱按账号缓存；`SettingsModal` 删除账号时同步清除本地目录筛选；补充折叠侧栏删除/禁用与会话过期重登的测试。

### t0295_gen_f0002 - 账号过滤视图删除/撤销只更新分账号缓存，聚合缓存短暂残留已删记录

- 严重度：minor
- 锚点：AC-0003「点击标题恢复全部账号视图」
- 位置：`src/frontend/src/components/local_outbox.tsx:203-215`
- 问题：`OutboxDetail.act` 仅对当前 `cacheKey`（过滤视图为 `['outgoing','account',id]`）做 `setQueryData` 与 `invalidateQueries`。过滤视图内删除或撤销后切换到标题聚合视图，`['outgoing']` 缓存仍是旧数据，挂载时会先渲染已删除/旧状态行再后台刷新。
- 建议：动作后同时按前缀 `['outgoing']` 失效或同步两类缓存。

### t0295_gen_f0003 - AC-0003 过滤视图下删除/撤销与轮询续写缺少直接断言

- 严重度：minor
- 锚点：AC-0003
- 位置：`src/frontend/src/components/local_outbox.test.tsx:52`、`tests/e2e/full_stack.spec.ts:1245`
- 问题：新增单测与全栈测试覆盖了按账号过滤、分页、详情打开、标题恢复聚合，但「删除/撤销保持在该账号范围」「轮询续写仍带账号参数」仅靠代码路径推断，未有测试直接覆盖。
- 建议：在账号过滤视图补一条删除/撤销（或等待轮询请求）后断言请求仍带 `account_id` 且停留在单账号列表的用例。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：无
- 本轮新发现：3 条（1 important，2 minor）
- 未进表的提示：`Sidebar.tsx` 的 `renderLocalFolder` 与 `renderCategory` 账号行结构重复，后续可抽公共渲染函数；`/api/outgoing` 的 `content['sender_id']` 过滤未新增专用索引（大规模性能已列入有意不测，仅作观察）。
- 总体判断：核心折叠、按账号过滤、图标与分页实现和黑盒证据基本扎实，但 AC-0005 的失效清理依赖 Sidebar 挂载且未覆盖会话重置，存在可复现的残留过滤视图，需修复后重审。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`Sidebar.tsx:733-808` 的本地入口复用分类的 `tree-disclosure` 与 `renderDisclosureIcon`，带 `展开/折叠` aria-label、`aria-expanded`，默认不展开且切换只改展开集合；组件测试与 e2e t0282 覆盖父折叠隐藏与几何对齐。
- AC-0002：TICK-VALID，re_verified。`Sidebar.tsx:745-763` 仅渲染 `visibleAccounts`（启用账号），账号行沿用 `tree-category-account`/`AccountIcon`/`CopyAddress`/`active`；展开键 `local:outbox`/`local:codes` 通过后端 `Identifier` 校验并由全栈 e2e 验证刷新保持；`openOutboxAccount/openCodesAccount` 走 `navigationReset` 保证互斥选中。
- AC-0003：TICK-VALID，re_verified。`outgoing.py:127-128` 在游标与 limit 前按 `sender_id` 过滤；`local_outbox.tsx` 查询键、分页、详情与缓存按 `outboxAccountId` 隔离，组件测试与全栈 e2e 验证过滤、加载更早、详情与标题恢复聚合；删除/撤销与轮询直接断言缺口见 f0003（实现路径经核对成立）。
- AC-0004：TICK-VALID，re_verified。`verification_codes.py:155-164` 在游标与条数限制前加 `Message.account_id` 过滤；`CodeFolder` 查询键与请求带账号且分页游标连续；组件测试、PG 集成测试与 stub 浏览器 e2e 覆盖过滤、翻页不遗漏、非法 UUID 拒绝。
- AC-0005：TICK-VOID，re_verified。禁用账号在 Sidebar 挂载时清除筛选与非法 UUID 422 已验证，但折叠侧栏下禁用/删除账号及会话过期重登不清理筛选与缓存，不满足 AC-0005 全部失效场景（f0001）。
- AC-0006：TICK-VALID，re_verified。`Sidebar.tsx` 以 `ShieldCheck` 替换 `Keyboard`，组件测试与 e2e t0295 断言 `lucide-shield-check`、无 `lucide-keyboard`、桌面/手机抽屉与分类图标几何一致，SVG 沿用 `currentColor` 主题色。

coverage = 6 / 6

verdict: FAIL

## Round 2 (2027-01-02T15:17:47+08:00)

reviewed_scope: 8107bbd224b1987a

### 前轮 finding 复核

- t0295_gen_f0001：已消除。`src/frontend/src/App.tsx:63-93` 新增账户查询监听，在账户禁用/删除（含桌面侧栏折叠、Sidebar 未挂载）时清除失效本地目录筛选并移除分账号发件箱/验证码缓存；`App.tsx:32-36` 的 `resetSessionState` 在 `UNAUTHORIZED_EVENT` 与登录成功时重置导航并清除 `['outgoing']` 与验证码缓存；`SettingsModal.tsx:322-325` 删除账号同步清理分账号发件箱缓存与本地筛选。`app.sessionCache.test.tsx` 覆盖会话重置与禁用/删除清理，`tests/e2e/full_stack.spec.ts:1320-1324` 真实浏览器覆盖折叠侧栏后停用过滤账号并清空列表（全栈 23 passed）。
- t0295_gen_f0002：已消除。`src/frontend/src/components/local_outbox.tsx:203-220` 删除/撤销同时更新聚合与分账号缓存并按 `queryKeys.outgoing` 前缀取消与失效；新增测试断言聚合缓存同步移除已删草稿与撤销状态。
- t0295_gen_f0003：已消除。`src/frontend/src/components/local_outbox.test.tsx` 新增用例覆盖过滤视图删除、撤销与 2.5s 轮询续写请求始终携带 `account_id` 且聚合缓存刷新。

本轮新发现：0 条

未进表的提示：`clearLocalAccountFilter` 手写复述 `navigationReset` 字段（有意不重置 `settingsOpen` 以保持设置页不关闭）；后续可抽公共重置构造避免字段漂移。`renderLocalFolder` 与 `renderCategory` 账号行结构重复的观察仍保留。

总体判断：前轮阻塞项已从根因消除且新增单测、会话测试与真实浏览器全栈断言覆盖，全部 AC 复验成立，无新阻塞问题。

系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`Sidebar.tsx:733-808` 本地入口复用分类折叠按钮与 `renderDisclosureIcon`，具备一致位置、方向、可访问名称、`aria-expanded` 与切换行为；组件测试与 e2e t0282 覆盖默认折叠、父折叠隐藏与桌面/手机抽屉对齐。
- AC-0002：TICK-VALID，re_verified。`Sidebar.tsx:745-763` 仅渲染启用账号，账号行沿用分类图标、邮箱、缩进、行高与选中态；`local:outbox`/`local:codes` 展开键经后端偏好持久化并由全栈 e2e 验证跨刷新保持；账号行点击经 `openOutboxAccount`/`openCodesAccount` 与 `navigationReset` 实现互斥选中。
- AC-0003：TICK-VALID，re_verified。`outgoing.py:127-128` 在游标与 limit 前按 `sender_id` 过滤；`local_outbox.tsx` 查询键、分页、轮询、详情、删除/撤销与缓存按账号隔离，新增测试与全栈 e2e 验证过滤、加载更早、轮询续写、详情、删除/撤销及标题恢复聚合。
- AC-0004：TICK-VALID，re_verified。`verification_codes.py:155-164` 在游标与条数限制前按 `account_id` 过滤；`CodeFolder` 使用分账号查询键与 `account_id`/`cursor` 参数，组件测试、PG 集成测试与 stub 浏览器 e2e 覆盖过滤、分页连续、非法 UUID 拒绝与原信/遮码路径。
- AC-0005：TICK-VALID，re_verified。`App.tsx` 账户有效性 effect 与 `resetSessionState`、`SettingsModal.tsx:322-325`、`Sidebar.tsx:119-124` 共同覆盖 Sidebar 挂载/折叠侧栏下账号禁用或删除及会话重置的筛选清除与缓存清理，`app.sessionCache.test.tsx`、`SettingsModal.test.tsx` 与 full_stack e2e 折叠侧栏停用断言验证；非法或非 UUID `account_id` 由两接口 422 拒绝。
- AC-0006：TICK-VALID，re_verified。`Sidebar.tsx` 使用 `ShieldCheck` 替换 `Keyboard`，组件测试与 e2e 断言 `lucide-shield-check`、无 `lucide-keyboard`、桌面侧栏与手机抽屉图标几何尺寸一致并沿用主题色。

coverage = 6 / 6

verdict: PASS
