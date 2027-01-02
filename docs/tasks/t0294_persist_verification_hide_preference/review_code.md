# Task review t0294（reviewer_focus: 代码）

- task：`t0294_persist_verification_hide_preference`
- spec：`docs/tasks/t0294_persist_verification_hide_preference/task.md`
- diff_anchor：`cf278952f1f6ce460e2c7d5c763806f0dbb94cf9`
- target：`git diff cf278952f1f6ce460e2c7d5c763806f0dbb94cf9`
- round：1
- reviewed_at：2027-01-02T14:15:47+08:00

reviewed_scope: 887ce400697c857b

## Findings

### t0294_code_f0001 - 侧栏「全部展开/折叠目录」与删除分组清理直接改 store，展开集合未写回服务端

- 严重度：important
- 锚点：AC-0001（已展开的分组/分类/账号集合均以服务端为权威保存，并在刷新、重新登录及另一浏览器会话中恢复同一值）
- 位置：`src/frontend/src/components/Sidebar.tsx:418-431`（`toggleAccountFolderTrees`）、`src/frontend/src/components/Sidebar.tsx:357-360`（`deleteGroup`）
- 问题：单条账号/分组/分类展开走 `mailStore.ts` 的 `toggleSidebarAccount`/`toggleSidebarGroup`/`toggleSidebarCategory`（内部 `queuePreferencePatch`），但批量路径绕过了 action 直接 `useMailStore.setState`：
    - 点击分组标题或账号列表区的「全部展开目录」/「全部折叠目录」（调用点 `Sidebar.tsx:866`、`Sidebar.tsx:1103`）只修改 `expandedSidebarAccounts` 内存状态，不调用 `queuePreferencePatch`，无任何 PATCH `/api/preferences` 请求。可复现失败场景：登录后在侧栏点击「全部展开目录」→ 刷新或另一浏览器登录 → `loadPreferences` 用服务端 `expanded_sidebar_accounts`（旧值）覆盖 store，全部展开状态消失；若该浏览器此前失败重试或清空本地存储，状态直接丢失。AC-0001 明确要求展开的账号集合以服务端为权威保存并跨刷新恢复，此路径缺失实现。
    - 删除分组（`Sidebar.tsx:357-360`）本地过滤 `expandedSidebarGroups`/`expandedSidebarCategories` 同样不写回，服务端文档长期残留已删除分组标识（UI 忽略但权威值与本地不一致；刷新后这些标识重新进入 store）。
    - 现有单测 `preferences_sync.test.ts` 只覆盖 store action 链路，未覆盖上述组件内直接 `setState` 路径，故未被发现。
- 建议：为展开集合补齐可写回的操作入口（如 `setExpandedSidebarAccounts`/`syncExpandedSidebar` 类 action，内部 `set` 后 `queuePreferencePatch`），让 `toggleAccountFolderTrees` 与 `deleteGroup` 清理统一经由该入口；或在 store action 内提供过滤/批量设置并排队补丁，保证所有变更持久化集合的写入都经过同一写回通道。

### t0294_code_f0002 - 偏好读取失败期间修改偏好被静默丢弃，重试后本地修改回退

- 严重度：minor
- 锚点：AC-0005（失败状态不得当作成功持久化，用户重试后恢复同步）
- 位置：`src/frontend/src/store/preferencesSync.ts:42-50`、`src/frontend/src/store/preferences.ts:230-234`
- 问题：`loadPreferences` 捕获读取失败后只设置 `preferencesError` 与 `configurePreferenceRetry`，未安装 `transport`；此时用户修改任何偏好（例如当前读取失败提示显示时勾选「隐藏验证码」），setter 先改本地界面并调用 `queuePreferencePatch`，但 `if (!transport) return` 直接静默丢弃，不产生任何 PATCH 也不更新错误提示。随后点击提示条「重试」：`retryPreferences` 因 `transport` 为空走 `reloadPreferences()`，GET 成功后 `useMailStore.setState({ ...preferences })` 用服务端旧值覆盖本地，用户刚才的修改无提示消失。读取失败提示条可见，故不升级为 blocking；但与「失败状态不当作成功持久化 / 重试恢复同步」的恢复语义不一致。
- 建议：读取失败时也配置同步 transport（或提前在认证后安装 transport，使后续修改尝试 PATCH 并在失败时进入写失败提示与 pending 队列），并让重试重新加载后保留/重放期间排队的补丁；或在 `transport` 缺失时把修改队列保留并在下次成功加载后显式提示/补写。

## 结论

- 本轮新发现：2 条（important 1、minor 1）
- 未进表的提示：
    - 文件过大：`tests/e2e/full_stack.spec.ts` 物理行数 1519（本 task 新增 266 行），超过测试源码 1200 行阈值；`src/frontend/src/components/Sidebar.tsx` 1220 行（本 task diff 未触及该文件，不计入）。其余 diff 触及文件均在阈值内（`mailStore.ts` 244、`preferences.ts` 280、`preferences_sync.test.ts` 292、`test_preferences.py` 284、`accounts/preferences.py` 189、`App.tsx` 369）。`schemas/openapi.json` 与 `api/generated/schema.ts` 为生成物排除。
    - 圈复杂度：新增/变更函数分支简单（最大约 `flushPreferences` CC≈7、`update_preferences` CC≈6、`readLegacyPreferences` CC≈8），未达 ≥10 提示阈值，无工具例外。
    - 范围外观察：后端 `GET /api/preferences` 对损坏文档整体回退默认值（含未知/未来字段因 `extra="forbid"` 一并失效），与 AC-0003「按默认值处理」一致，仅作记录。
- 总体判断：主要链路（后端白名单校验与并发合并、认证与 CSRF、首次迁移、服务端权威覆盖、写入失败提示与重试、主题首屏镜像）实现与测试证据扎实，但展开账号/分组集合存在批量路径绕过服务端写回，AC-0001 未完整落地，需修复后重审。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。`Sidebar.tsx:418-431` 的 `toggleAccountFolderTrees` 与 `Sidebar.tsx:357-360` 的 `deleteGroup` 直接 `useMailStore.setState` 修改展开集合，不经 `queuePreferencePatch`，不写回服务端；其余偏好均有 store action 排队写回并经 e2e 验证。
- AC-0002：TICK-VALID，re_verified。`verification_codes.tsx:112` 改为调用 `setHideCodes`，`CodeButtons`/`CodeFolder`/`MessageList`/`MessageReader`/`correspondence` 均订阅 `hideCodes` 遮码，复制函数始终复制明文 `code` 且切换不失效查询；`.scratch/e2e_t0294/full_stack.log` 第 16 项通过跨刷新/跨浏览器遮码断言。
- AC-0003：TICK-VALID，re_verified。`preferencesSync.ts:22-32` 仅在 `initialized=false` 时读取 `mail-ui-storage` 并通过 `only_if_uninitialized` 原子迁移，服务端 `accounts/preferences.py:161-188` 以 `FOR UPDATE`/`on_conflict_do_nothing` 串行合并、已有记录不改写；`fromApiPreferences`/`readLegacyPreferences` 过滤非法枚举与损坏数据，后端 `_parse_preferences` 对坏文档回退默认；e2e 第 1 项与 `test_preferences.py` 覆盖。
- AC-0004：TICK-VALID，re_verified。`App.tsx:69-89` 主题应用/跟随系统逻辑未改，`mailStore.ts` persist 持续把服务端主题写入 `mail-ui-storage` 镜像供 `theme_bootstrap.js` 首帧读取；e2e 第 1 项验证刷新后 `data-theme` 与服务端一致，`viewModeOverrides` 仍不进 partialize。
- AC-0005：TICK-VALID，re_verified。`preferences_sync_notice.tsx` 以 `role="alert"` 可见提示和「重试」按钮呈现错误，`preferences.ts:245-280` 失败保留合并后的 `pendingPatch` 并在重试/再次修改时重发、成功后清空错误；后端事务 `update_preferences_app` 提交失败回滚保留最后成功值；e2e 第 14 项验证 503 提示、服务端仍为旧值、重试后成功。
- AC-0006：TICK-VALID，re_verified。`api/app.py:176` 以 `Depends(require_auth)` 挂载路由，匿名 GET/PATCH 返回 401，`require_auth` 对非安全方法执行 CSRF 校验（缺/错 header 403）；`PreferencesUpdateIn`/`UiPreferencesPatch` 用 `extra="forbid"`、Literal、`Field(ge/le)`、`StringConstraints`、列表 `max_length=1000` 在进入 handler 前整体校验，非法载荷 422 且无部分写入；`get_public_settings` 仅返回白名单键，偏好行不影响既有设置接口；`test_preferences.py:81-246` 覆盖。
- AC-0007：TICK-VALID，re_verified。`mailStore.ts:216-234` partialize 仅含偏好字段，`threadEnabled`/`viewModeOverrides`/`search`/`selectedKey`/`selectedIds`/`mobileSidebarOpen`/`mobileView` 既不进本地持久化也不调用 `queuePreferencePatch`；服务端仅读写 `app_settings` 中 `ui_preferences_v1` 单行，不触及账号/分组/邮件/草稿/翻译缓存表；`preferences_sync.test.ts:263-274` 与 `persistence.test.ts` 断言。

coverage = 7 / 7

verdict: FAIL

## Round 2 (2027-01-02T14:32:07+08:00)

reviewed_scope: ffc187421cd40ab8

### 前轮 finding 复核

- `t0294_code_f0001`（important，展开集合批量路径未写回服务端）：已消除。`Sidebar.tsx:354-357` 删除分组改调 `useMailStore.getState().removeSidebarGroupState(groupId)`，`Sidebar.tsx:414-421` 批量展开/折叠改调 `toggleSidebarAccountTrees(targetAccountIds)`；两者在 `mailStore.ts:201-222` 均 `set` 后调用 `queuePreferencePatch` 写回服务端，且 `removeSidebarGroupState` 在无变化时跳过请求、分类前缀过滤保留 `group:${groupId}:` 规则（与 `Sidebar.tsx:623` 一致）。回归覆盖：`preferences_sync.test.ts:302-333` 断言批量展开与删除分组清理分别产生 PATCH；`Sidebar.test.tsx:1370-1402` 断言组件链路调用 transport；`.scratch/e2e_t0294/full_stack.log` 第 17 项（`full_stack.spec.ts:1227`）真实后端刷新保持用例通过。全文 grep 未再发现绕过 store action 直接 `setState` 修改持久化偏好字段的路径。
- `t0294_code_f0002`（minor，读取失败期间修改偏好被丢弃）：已消除。`preferences.ts:250-255` 在无 transport 时仅累积 `pendingPatch`；`preferencesSync.ts:47-54` 重试读取成功后以 `applyPendingPreferences(preferences)` 合并待写补丁再写入 store，并交由 `configurePreferenceSync`（`preferences.ts:197-205`）调度补发 PATCH，失败仍进入写失败提示。回归覆盖：`preferences_sync.test.ts:277-300` 断言读取失败期间 `setTheme` 不发 PATCH 且重试后补发 `{ theme: 'dark' }` 并保留本地值；`.scratch/e2e_t0294/frontend_npm_test.log` 记录全量 79 文件 803 测试通过。

### 本轮新发现

- 本轮新发现：0 条。

### 结论

- 前轮 finding 复核：f0001 已消除，f0002 已消除；两处修复均经当前 worktree diff、组件/store 源码、单测断言与最新端到端日志核实，未采信实施侧自述。
- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大：`tests/e2e/full_stack.spec.ts` 物理行数 1537（本 task 净增），超测试源码 1200 行阈值，仅作提示不阻断；`src/frontend/src/components/Sidebar.tsx` 1207 行但本 task diff 为净减少（-7），不触发。其余 diff 触及文件均在阈值内；`schemas/openapi.json`、`api/generated/schema.ts` 为生成物排除。
    - 圈复杂度：本轮新增/修改函数（`toggleSidebarAccountTrees`、`removeSidebarGroupState`、`loadPreferences`、`retryPreferences`）分支均简单，CC 未达 ≥10 提示阈值。
    - 范围外观察：`SettingsModal.tsx:686-700` 的删除分组入口未调用 `removeSidebarGroupState`（基线版本同样未清理本地展开集合），服务端文档可能保留已删分组标识；侧栏渲染按现有分组 id 匹配，失效标识被忽略，不违反 AC-0003，且非本轮引入，仅记录。
- 总体判断：前轮两个 finding 均已完整修复且无回归，新增偏好接口、服务端权威存储、迁移、写失败重试与隐藏验证码跨会话恢复链路实现与最新证据一致，全部 AC 打勾成立。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`mailStore.ts:110-238` 所有持久化偏好 setter 与应用写回（含 `toggleSidebarAccountTrees`/`removeSidebarGroupState`）均排队 `queuePreferencePatch`，服务端 `accounts/preferences.py` 合并保存；`preferences_sync.test.ts:218-260` 覆盖全字段，`full_stack.spec.ts:180`（主题/遮码/宽度/展开分类/排序跨刷新与独立上下文）及 `full_stack.spec.ts:1227`（批量展开跨刷新）在 `.scratch/e2e_t0294/full_stack.log` 均通过。
- AC-0002：TICK-VALID，re_verified。`verification_codes.tsx:112` 改调 `setHideCodes`，`CodeButtons`/`CodeFolder`/`MessageList.tsx:41,501`/`MessageReader.tsx:106,395`/`correspondence.tsx:37` 均订阅 `hideCodes` 即时遮码或显示；复制路径始终传明文 `code`；`code_folder.test.tsx`、`MessageList.test.tsx:125-153`、`MessageReader.test.tsx:592-615`、`correspondence.test.tsx:45-48` 断言切换即时生效且验证码列表请求数不变；`full_stack.log` 第 16 项跨刷新/另一上下文保持通过。
- AC-0003：TICK-VALID，re_verified。`preferencesSync.ts:19-54` 仅在 `initialized=false` 时读取 `mail-ui-storage` 并以 `only_if_uninitialized` 迁移；`accounts/preferences.py:160-185` 以 `FOR UPDATE` 与 `on_conflict_do_nothing` 保证已有记录不被覆盖；`preferences.ts:143-183` 过滤非法枚举/损坏/越界值；后端 `_parse_preferences` 对坏文档回退默认；`preferences_sync.test.ts:58,141,179`、`test_preferences.py:108,219,251` 与 `full_stack.log` 第 1 项验证。
- AC-0004：TICK-VALID，re_verified。`App.tsx:64-90` 主题应用与跟随系统逻辑未改；`mailStore.ts:244-260` 持久化主题镜像供 `theme_bootstrap.js` 首帧读取，`preferences_sync.test.ts:191` 断言服务端主题写回本地镜像；`viewModeOverrides` 不进 partialize；`full_stack.log` 第 1 项断言刷新与本地旧值篡改后仍应用服务端主题 `data-theme=dark`。
- AC-0005：TICK-VALID，re_verified。`preference_sync_notice.tsx:5-14` 以 `role="alert"` 可见提示并提供重试；`preferences.ts:226-255` 失败保留合并后的 `pendingPatch` 并上报错误，重试或再次修改成功后清空错误；`application/preferences.py:32-44` 事务提交失败回滚保留最后成功值；`preferences_sync.test.ts:118-137,194-216,277-300` 与 `full_stack.log` 第 14 项（503 提示、服务端旧值、重试后成功）通过。
- AC-0006：TICK-VALID，re_verified。`api/app.py:176` 以 `Depends(require_auth)` 挂载路由，`deps.py:66-75` 对非安全方法执行 CSRF 校验；`accounts/preferences.py` 全模型 `extra="forbid"`、字面量枚举、`Field(ge/le)`、`StringConstraints`、列表 `max_length=1000` 并拒绝显式 null，`api/preferences.py` 顶层模型同样禁止额外字段；`test_preferences.py:81-246` 覆盖 401/403、422 零部分写入及设置接口回归；`settings_store.py:30-70` 白名单未变，偏好行不影响既有设置接口。
- AC-0007：TICK-VALID，re_verified。`mailStore.ts:244-260` partialize 仅含偏好字段，`threadEnabled`/`viewModeOverrides`/`search`/`selectedKey`/`selectedIds`/`mobileView` 不持久化也不排队补丁；`test/persistence.test.ts` 与 `preferences_sync.test.ts:263-274` 断言；后端仅读写 `app_settings` 中 `ui_preferences_v1` 单行（`accounts/preferences.py`），不触及账号、分组、邮件、草稿或翻译缓存表。

coverage = 7 / 7

verdict: PASS
