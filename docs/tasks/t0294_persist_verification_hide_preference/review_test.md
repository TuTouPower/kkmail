# Task review t0294（reviewer_focus: 测试）

- task：`t0294_persist_verification_hide_preference`
- spec：`docs/tasks/t0294_persist_verification_hide_preference/task.md`
- diff_anchor：`cf278952f1f6ce460e2c7d5c763806f0dbb94cf9`
- target：`git diff cf278952f1f6ce460e2c7d5c763806f0dbb94cf9`
- round：1
- reviewed_at：2027-01-02T14:19:00+08:00

reviewed_scope: 887ce400697c857b

## Findings

### t0294_test_f0001 - 侧栏批量展开目录与删除分组清理改动展开集合无服务端写回断言，AC-0001 对应路径漏测

- 严重度：important
- 锚点：AC-0001（已展开的分组/分类/账号集合以服务端为权威保存并在刷新后恢复）
- 位置：`src/frontend/src/components/Sidebar.tsx:418-431`（`toggleAccountFolderTrees`）、`src/frontend/src/components/Sidebar.tsx:357-360`（`deleteGroup`）、`src/frontend/src/components/Sidebar.test.tsx:1368-1405`（`p062`）、`src/frontend/src/store/preferences_sync.test.ts`（`routes every persisted preference setter to the backend and keeps session state local`）
- 问题：单条账号/分组/分类展开经由 `mailStore.ts` 的 `toggleSidebarAccount`/`toggleSidebarGroup`/`toggleSidebarCategory` 调用 `queuePreferencePatch`，但批量路径直接在组件内 `useMailStore.setState`：
    - `toggleAccountFolderTrees`（分组标题与账号列表区的「全部展开目录/全部折叠目录」）只修改内存 `expandedSidebarAccounts`，不调用 `queuePreferencePatch`，不发出 `PATCH /api/preferences`。真实用户点击「全部展开目录」后刷新或换浏览器登录，`loadPreferences` 会用服务端旧 `expanded_sidebar_accounts` 覆盖，展开状态丢失。
    - `deleteGroup` 直接过滤 `expandedSidebarGroups`/`expandedSidebarCategories`，删除分组标识不写回服务端，刷新后旧标识从服务端重新进入 store。
    - 现有测试只覆盖 store action 单条链路和本地状态：`Sidebar.test.tsx` 的 `p062` 仅断言 `useMailStore.getState()` 的展开集合，未配置 transport 也未断言 PATCH；`preferences_sync.test.ts` 只调用单条 action；全栈端到端只验证首次迁移的 `expanded_sidebar_categories`，未覆盖批量展开与删除分组写回；最终交付物中这两条路径确实无任何服务端写入断言，故 AC-0001 的该行为被缺陷绕过而测试仍绿。
- 建议：让 `toggleAccountFolderTrees` 与 `deleteGroup` 统一经 store action（内部 `set` 后 `queuePreferencePatch`）；在 `Sidebar.test.tsx` 配置 `configurePreferenceSync({ transport })` 断言点击「全部展开目录」「全部折叠目录」和删除分组时上报 `expanded_sidebar_accounts`/`expanded_sidebar_groups`/`expanded_sidebar_categories`，并补充真实后端端到端验证刷新后恢复。

### t0294_test_f0002 - 读取偏好失败期间修改偏好再重试的恢复路径无测试

- 严重度：minor
- 锚点：AC-0005（失败状态不作为成功持久化，用户重试后恢复同步）
- 位置：`src/frontend/src/store/preferences_sync.test.ts`（`shows a read failure and retries loading preferences`）、`src/frontend/src/store/preferencesSync.ts:42-50`
- 问题：读取失败测试只执行「GET 失败 → 点击重试 → GET 成功加载服务端值」；未覆盖读取失败提示显示期间用户修改偏好（如切换隐藏验证码）再重试的路径。当前实现读取失败时未安装 transport，`queuePreferencePatch` 静默丢弃本地修改，重试成功后服务端旧值覆盖界面，修改无提示丢失，现有测试无法暴露该行为。
- 建议：增加用例：GET 首次失败后调用 `setHideCodes(false)` 等修改，再触发重试成功，断言修改被保留并补发 PATCH（或明确失败提示与恢复语义）。

### t0294_test_f0003 - 非法载荷零部分写入测试未包含「合法字段 + 非法字段」组合

- 严重度：minor
- 锚点：AC-0006（非法载荷返回 4xx 且不产生部分写入）
- 位置：`tests/mail_core/test_preferences.py:187-213`（`test_preferences_reject_invalid_payload_without_partial_writes`）
- 问题：参数列表中的非法载荷均只含非法字段或空对象，没有同时携带合法待写字段。测试先写入 `theme=dark, sidebar_width=300`，再提交纯非法载荷并断言未变化，无法验证「同一请求内合法字段不会被先行写入」的原子性；若实现按字段逐个校验写入，该测试仍可通过。
- 建议：增加组合载荷（例如 `{"preferences": {"theme": "light", "sidebar_width": 999}}` 与 `{"preferences": {"hide_codes": false, "sidebar_sections": {"all_accounts": null}}}`），断言 422 且原有 `theme`/`sidebarWidth`/`hide_codes` 均未变化。

### t0294_test_f0004 - 隐藏验证码对普通列表/阅读器标题的即时遮码与切换不触发额外验证码查询缺少断言

- 严重度：minor
- 锚点：AC-0002（验证码目录记录、普通邮件列表以及阅读器标题/会话历史显示即时切换；切换不触发额外同步）
- 位置：`src/frontend/src/components/code_folder.test.tsx:42-82`、`src/frontend/src/test/...`（现有测试）、`tests/e2e/full_stack.spec.ts`（`t0294: 隐藏验证码偏好跨刷新与另一浏览器保持`）
- 问题：端到端只验证验证码目录 pane 的遮码与解锁；单测 `code_folder.test.tsx` 切换复选框时只断言 store `hideCodes` 与目录内 `.code-digits`，未断言普通邮件列表主题、阅读器标题及会话历史摘要随 `hideCodes` 即时切换；也未断言切换前后 `/api/mail/verification-codes` 请求计数不变（无额外同步）及遮码状态下复制仍返回明文、切换后列表数据不变。
- 建议：补充组件测试驱动 `MessageList`/`MessageReader`/`correspondence` 在切换 `hideCodes` 后断言遮码文本变化；在 `code_folder.test.tsx` 记录 `fetch` 调用次数并断言两次切换不增加请求，且遮码/显示状态复制均调用明文。

## 结论

- 未进表的提示：
    - 审查期间工作区在 14:17 之后出现并发改动（`Sidebar.tsx`、`mailStore.ts`、`preferences.ts`、`preferencesSync.ts`、`Sidebar.test.tsx`、`preferences_sync.test.ts`、`full_stack.spec.ts` 等，`task.md` 打勾状态被回退），已超出本次派审指纹 `887ce400697c857b`；本报告按该指纹对应快照出具，当前工作区须补足验证并按新指纹重新派审。
    - `tests/e2e/full_stack.spec.ts` 的 `beforeEach` 仅在 `initialized` 时 PATCH 默认值，不清理记录；首个迁移用例依赖全新数据库且位于文件首项，若后续新增偏好的用例排在前面或复用同一服务端会误报失败，属轻微隔离脆弱性。
    - `preferences_sync.test.ts` 用例名「drops explicit null shortcuts」实际断言输出 `{ ui_reference_shortcut: null }`，仅命名不准确。
- 改测方向复核：`verification_codes.test.tsx` 将「刷新恢复遮码」预期改为本地镜像/刷新保留，符合 spec 上下文区「合并 t0293 的测试修正，取代其刷新恢复遮码断言」的规格变化；`persistence.test.ts` 增补 `hideCodes`/`sidebarCollapsed`/`sortNewest` 与 `local_outbox.test.tsx` 先等待列表行渲染均属规格驱动的预期修正，非迁就实现。无实现驱动弱化。
- 本轮新发现：4 条
- 总体判断：现有测试仅覆盖单条 store action，批量展开/删除分组绕过写回通道的真实缺陷未被任何测试捕获，AC-0001 打勾不成立，判 FAIL。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。侧栏 `toggleAccountFolderTrees` 与 `deleteGroup` 直接 `setState` 不经 `queuePreferencePatch`，无测试断言批量展开/删除分组的服务端 PATCH 与刷新恢复；端到端仅覆盖迁移分类值与宽度/排序/主题。
- AC-0002：TICK-VALID，re_verified。`verification_codes.tsx:112` 调用 `setHideCodes`；`code_folder.test.tsx` 覆盖目录切显隐与明文复制；`full_stack.log` 第 16、29 项覆盖跨刷新与跨浏览器遮码保持。
- AC-0003：TICK-VALID，re_verified。`preferencesSync.ts:22-32` 仅在 `initialized=false` 时带 `only_if_uninitialized` 迁移；`test_preferences.py` 校验已有记录不覆盖与损坏文档回退默认；端到端首用例验证本地旧值不再覆盖服务端。
- AC-0004：TICK-VALID，re_verified。`preferences_sync.test.ts` 断言服务端主题写回本地 `mail-ui-storage` 镜像；既有 `t032 AC-007` 验证首帧读取本地缓存；端到端验证认证后主题立即应用。
- AC-0005：TICK-VALID，re_verified。`preference_sync_notice.tsx` 可见 `role=alert` 错误与重试；`preferences_sync.test.ts` 覆盖写失败保留 pending 与重试成功；`full_stack.log` 第 14 项覆盖 503 提示、服务端保留旧值与重试成功。
- AC-0006：TICK-VALID，re_verified。`test_preferences.py` 覆盖匿名 401、缺/错 CSRF 403、10 组非法载荷 422 无部分写入、`/api/settings` 回归及并发合并；错误消息与状态码断言有效。
- AC-0007：TICK-VALID，re_verified。`preferences_sync.test.ts` 断言会话/搜索/选中/移动端字段不进本地存储且未触发 `updatePreferences`；后端偏好独立存 `ui_preferences_v1` 行。

coverage = 7 / 7

verdict: FAIL

## Round 2 (2027-01-02T14:31:45+08:00)

reviewed_scope: ffc187421cd40ab8

### 前轮 finding 复核

- t0294_test_f0001（important）：已消除。`src/frontend/src/components/Sidebar.tsx:418` 改为调用 `useMailStore.getState().toggleSidebarAccountTrees`，`Sidebar.tsx:357` 改为调用 `removeSidebarGroupState`；`src/frontend/src/store/mailStore.ts:201-226` 两个 action 均 `set` 后 `queuePreferencePatch`。测试侧：`Sidebar.test.tsx:1371-1406`（p062）配置 transport 并断言点击分组「全部展开」写入 `expandedSidebarAccounts: ['acc-1']` 与 `expandedSidebarGroups: ['group-1']`；`preferences_sync.test.ts:301-334` 断言批量展开与删除分组清理分别上报 `expanded_sidebar_accounts`、`expanded_sidebar_groups`/`expanded_sidebar_categories`；`.scratch/e2e_t0294/full_stack.log` 第 17 项在真实 FastAPI+PostgreSQL 上验证批量展开/折叠跨刷新写入服务端。
- t0294_test_f0002（minor）：已消除。`preferences_sync.test.ts:276-299` 新增读取失败期间 `setTheme('dark')` 后重试的用例，断言本地修改保留、重试后补发 `PATCH {theme: 'dark'}`、错误清除；对应实现 `preferences.ts` 的 `applyPendingPreferences` 与 `preferencesSync.ts` 在加载成功后安装 transport 时重放 pending patch。
- t0294_test_f0003（minor）：已消除。`tests/mail_core/test_preferences.py:200-201` 新增「合法字段 + 非法字段」组合载荷，`test_preferences_reject_invalid_payload_without_partial_writes` 断言 422 且 `theme`/`sidebar_width`/`hide_codes` 均保持原值，覆盖请求级原子性。
- t0294_test_f0004（minor）：已消除。`MessageList.test.tsx:125-153` 断言列表主题遮码/显示即时切换且 `/api/mail/inbox` 请求数不变；`MessageReader.test.tsx:592-618` 断言阅读器标题 `MR05` 即时切换；`correspondence.test.tsx:45-48` 断言会话摘要即时切换；`code_folder.test.tsx:56-88` 断言切换前后 `/api/mail/verification-codes` 请求计数不变，并且隐藏状态下复制操作仍复制明文 `001234`。

### 本轮新发现

无。

### 结论

- 前轮 finding 复核：4 条均已按 diff 与测试源码核实消除（见上）。
- 改测方向复核：本轮新增/修改测试均为规格驱动（首轮已确认的 `verification_codes.test.tsx` 刷新语义替换、`persistence.test.ts` 新增本地镜像字段、`local_outbox.test.tsx` 等待列表行渲染符合 t0293 合并与 AC 语义）；本轮无迁就实现改测。
- 本轮新发现：0 条
- 未进表的提示：
    - 可选覆盖扩展：`Sidebar.tsx:349-360` 删除分组组件点击路径只有 store action 单测（`preferences_sync.test.ts:323-333`），无组件级或全栈用例；p062 仅断言「全部展开」上报，未断言「全部折叠」调用 transport（全栈第 17 项已覆盖折叠后服务端不包含账号）。均不影响当前 AC 判定。
    - `tests/e2e/full_stack.spec.ts` 的 `beforeEach` 仅在 `initialized` 时重置默认偏好，首个迁移用例仍依赖全新数据库且排在文件首项；继续作为隔离脆弱性提示保留。
- 总体判断：前轮 4 条 finding 均真实修复并有有效断言与实景证据支撑，当前无未解决 critical/important，全部 AC 打勾成立，判 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`mailStore.ts:105-226` 全部持久化 setter 与批量/清理 action 经 `queuePreferencePatch` 写回，`preferences_sync.test.ts:211-274` 覆盖全部字段映射与会话状态隔离；`full_stack.log` 第 1、16、17 项验证迁移、刷新、重新登录与独立浏览器上下文恢复及服务端权威。
- AC-0002：TICK-VALID，re_verified。`MessageList.test.tsx:125-153`、`MessageReader.test.tsx:592-618`、`correspondence.test.tsx:45-48`、`code_folder.test.tsx:56-88` 覆盖目录/列表/阅读器标题/会话历史即时切换、隐藏状态复制明文与切换不增加验证码查询；`full_stack.log` 第 16 项覆盖跨刷新与另一浏览器显示/遮码双向保持。
- AC-0003：TICK-VALID，re_verified。`preferencesSync.ts:22-32` 仅在 `initialized=false` 时读取本地旧值并以 `only_if_uninitialized` 迁移；`preferences.ts:130-168` 过滤非法枚举/损坏数据；`test_preferences.py:155-235` 覆盖已有记录不覆盖与损坏文档回退默认；`full_stack.log` 第 1 项验证迁移后改写本地存储不影响服务端与已登录页面。
- AC-0004：TICK-VALID，re_verified。`App.tsx` 主题应用/跟随系统逻辑未改；`preferences_sync.test.ts:178-194` 断言服务端主题同步写入 `mail-ui-storage` 镜像；stub 端到端 `sidebar_tree.spec.ts` t032 AC-007（`stub_e2e_all.log` 第 45 项）验证首帧按已保存主题渲染；`full_stack.log` 第 1 项验证认证后无需刷新立即应用暗色主题。
- AC-0005：TICK-VALID，re_verified。`preference_sync_notice.tsx` 以 `role="alert"` 显示错误并提供重试；`preferences_sync.test.ts:196-229,276-299` 覆盖写失败保留 pending 与重试成功、读失败期间修改在重试后补发 PATCH；`full_stack.log` 第 14 项验证 503 可见提示、服务端保留旧值、重试后服务端更新。
- AC-0006：TICK-VALID，re_verified。`app.py:176` 以 `Depends(require_auth)` 挂载路由，`test_preferences.py:80-216` 覆盖匿名 401、缺/错 CSRF 403、12 组非法/组合载荷 422 且零部分写入、损坏文档回退与 `/api/settings` 回归、并发字段合并；既有 `test_settings_store.py`/`test_translation_api.py`/`test_auth.py` 覆盖翻译服务与 API 密钥设置端点。
- AC-0007：TICK-VALID，re_verified。`preferences_sync.test.ts:263-274` 断言会话/搜索/选中/临时覆盖/移动端字段不进本地存储且不触发偏好 PATCH；`persistence.test.ts:29-41` 固定本地镜像字段集合；后端 `accounts/preferences.py` 仅读写 `app_settings` 的 `ui_preferences_v1` 单行。

coverage = 7 / 7

verdict: PASS
