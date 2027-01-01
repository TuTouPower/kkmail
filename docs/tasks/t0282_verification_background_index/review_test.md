# Task review t0282（reviewer_focus: 测试）

- task：`t0282_verification_background_index`
- spec：`docs/tasks/t0282_verification_background_index/task.md`
- diff_anchor：`8dddfcf819c9700e9b3307533d58aec16b935420`
- target：`git diff 8dddfcf819c9700e9b3307533d58aec16b935420`
- round：1
- reviewed_at：2027-01-01T19:38:00+08:00

reviewed_scope: 0d9e696002bcb35a

## Findings

### t0282_test_f0001 - “迟到响应”用例在 abort 后重复 reject，迟到成功响应路径未真正验证

- 严重度：minor
- 锚点：AC-0006「迟到响应不能使其重新出现」
- 位置：`src/frontend/src/components/code_folder.test.tsx:104-134`（重点 `:111-114`、`:129-131`）
- 问题：第 3 次 fetch 的 mock 在 `init.signal` 的 abort 监听器内立即 reject（`apiRequest` 会把 caller signal 透传到 `fetch`），`cancelQueries` 触发后该 Promise 已经 settle；`:129` 的 `rejectSlow(new Error('late'))` 对已 settle Promise 是空操作，`:130-131` 断言在 `:128` 已成立，恒真。用例标题声称验证迟到响应不能恢复已删除记录，但从未投递一个迟到的成功响应（如忽略 abort、在失效后 resolve `[first]` 的响应）。若实现改为只 refetch 而不阻止迟到成功响应回填，本用例不会失败（`useMailCoreRealtime.test.ts:129-142` 只断言 cancel/invalidate 调用顺序）。
- 建议：把慢请求改为不监听 abort 的 deferred Promise，在 removal 失效与新一轮空响应完成后 resolve 旧数据（如 `[first]`），断言列表仍为空；abort 信号传播可保留为独立检查。

### t0282_test_f0002 - AC-0003 后台线程/重启与摘要失效缺直接覆盖

- 严重度：minor
- 锚点：AC-0003「没有浏览器访问时，历史邮件也能分批检查完毕，服务重启后延续已完成的进度」「标题、摘要或正文……旧候选失效」
- 位置：`tests/mail_core/test_verification_codes.py:290-293`、`:297-354`；`src/mail_core/worker/main.py:578-593`
- 问题：重启续跑仅用同一进程内新建 session（`:290-293`）模拟，未启动/停止 Worker 线程验证 `_verification_index_loop`/`run_index_batch` 的启动、停止与持续分批；全栈 E2E 仅覆盖单封 fixture 且无重启场景，后台线程仅被间接证明。失效用例只修改 subject 与 body，未单独验证仅 `snippet`（摘要）变化触发失效（触发器见 `src/mail_core/db/alembic/versions/20270101_0006_verification_index.py:29-31`）。
- 建议：补直调 `_verification_index_loop` 或 `run_index_batch`（含 stop_event）以及真实 Worker 重启后续跑的用例；失效用例增加仅改 `snippet` 的断言。

### t0282_test_f0003 - AC-0007 对比度、深浅色、选中态与相对字号未断言

- 严重度：minor
- 锚点：AC-0007「以比来源地址更大的高对比、加粗等宽数字展示」「深浅色、选中态和窄屏下长地址不挤掉或截断数字」及上下文测试策略「浏览器验证……数字对比度」
- 位置：`tests/e2e/sidebar_tree.spec.ts:800-802`、`tests/e2e/full_stack.spec.ts:852-858`、`src/frontend/src/components/code_folder.test.tsx:60-67`
- 问题：仅断言 `fontSize >= 20`、`fontWeight >= 700`、`fontFamily` 含 mono 及布局，未与来源地址字号（`.code-origin strong`）比较，也未断言前景/背景对比度、深色主题与 `.code-record.selected` 选中态下数字不被截断。若来源地址字号被提高到 22 而数字仍为 20，用例仍通过。
- 建议：浏览器用例中比较 `.code-digits` 与 `.code-origin strong` 的计算字号；按 WCAG 断言颜色对比度；分别切换 dark 主题与选中态断言数字完整可见。

### t0282_test_f0004 - AC-0006 明文存储与日志约束没有自动断言

- 严重度：minor
- 锚点：AC-0006「验证码不额外写入持久化明文存储或日志」
- 位置：`tests/mail_core/test_verification_codes.py:195-359`（新增用例仅断言 `has_code`/`code_dirty`）；相关实现 `src/mail_core/mail/application/verification_codes.py:122-137`
- 问题：无自动断言检查验证码明文不进入持久化存储或日志，仅能由 schema 设计（只存布尔）与人工 grep 实跑日志推断（`.scratch/e2e_t0282/api_fe949471aa4c.log`、`worker_fe949471aa4c.log` 未见 `001234`）。若错误日志打印 `hints` 或日后新增明文列，测试不会失败。
- 建议：在索引/worker 单测中用 `caplog` 捕获日志断言不含明文码，并查询相关表确认无明文码值。

### t0282_test_f0005 - AC-0001 分组副本无断言，父级图标区分仅间接成立

- 严重度：minor
- 锚点：AC-0001「两项图标彼此不同，且与其他分类和父级可区分……无空展开按钮、顶部重复入口或分组副本」
- 位置：`src/frontend/src/components/Sidebar.test.tsx:1515-1521`、`tests/e2e/sidebar_tree.spec.ts:688-723`
- 问题：图标区分只对比 `[data-ui="SB13"]` 六类与两项彼此；与父级（SB12 的 `MailOpen`）的区分只是因为“所有未读”恰好复用同一图标而间接成立，父级图标变更后无断言。带分组场景未断言 `.tree-groups-section` 内不出现 `[data-ui="SB25"]`/`[data-ui="SB26"]` 副本。
- 建议：把 `[data-ui="SB12"]` 图标加入对比集合并断言 5 个互不相同；在存在分组的 mock/浏览器场景断言分组区无本地目录副本。

## 结论

- 前轮 finding 复核：Round 1 首轮，无前轮 finding。
- 改测方向复核：无。`test_verification_codes.py` 旧断言改动对应 AC-0004「目录只读、不推进检查」的规格变化，改为显式 `index_pending` 并保留原有分页、过期、顺序与只读断言；`useMailCoreRealtime.test.ts:90,122` 的调用次数 4→5、5→6 对应 AC-0006 新增 verification-codes 失效，并新增显式断言；`full_stack.spec.ts` 断言为增强而非弱化；无删除测试、无 `.skip`/`.only`、无注释断言、无测试内 `eslint-disable`/`@ts-ignore`。
- 本轮新发现：5 条，均为 minor。
- 未进表的提示：
    - `tests/e2e/sidebar_tree.spec.ts` 的 14 条 Playwright 结果未留存到 `.scratch/e2e_t0282/`（该目录仅全栈日志）；`full_stack.log` 17 passed 及 API/Worker 日志与当前 worktree 时间一致（源码 ≤19:18，测试 ≤19:24:13，日志 19:25:59），证据与修改目标相关，AC-0001 桌面/手机几何结论仍依赖该次运行自述，建议归档其输出。
    - `tests/mail_core/test_verification_codes.py:150` 的 `assert not any(db.scalars(...))` 对 `Optional[bool]` 不精确（`False` 也会通过），建议改为 `all(v is None ...)`；主结论仍由 `:148-149` 支撑。
    - `useMailCoreRealtime.test.ts` 未覆盖 `folder.stats_updated` 的 `reconcile_deleted > 0` 新失效分支。
- 总体判断：无 critical/important；测试真实触达生产组件、只读 API、隔离 PostgreSQL 与真实全栈运行进程，8 条 AC 均有可信测试或实测证据支撑，仅余 minor 覆盖扩展，可 PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`Sidebar.test.tsx:1493-1543` 覆盖唯一入口、无展开按钮、图标区分、独占选中与折叠；`tests/e2e/sidebar_tree.spec.ts:676-752` 在 1200/375 视口校验几何对齐、图标与折叠；`tests/e2e/full_stack.spec.ts:836-837` 真实后端校验 SB25/SB26。
- AC-0002：TICK-VALID，re_verified。`Sidebar.test.tsx:1526-1541` 校验互斥 active 且无非 GET 请求；`sidebar_tree.spec.ts:732-740` 校验独占选中；既有全栈用例 `full_stack.spec.ts:735-770`（`.scratch/e2e_t0282/full_stack.log:23`）覆盖本地发件箱查看、续写、详情返回与零写请求。
- AC-0003：TICK-VALID，re_verified。`test_verification_codes.py:195-293` 覆盖启用账号有效位置、停用账号排除、新信优先、变更优先与持久进度；`:297-359` 覆盖标题/正文变更、补齐、移除及删除失效；`full_stack.spec.ts:828-833` 轮询证明未打开目录时 Worker 已完成识别（`full_stack.log:26`、`.scratch/e2e_t0282/api_fe949471aa4c.log:815`）。
- AC-0004：TICK-VALID，re_verified。`test_verification_codes.py:148-167` 断言目录读返回空、`has_pending` 为真、无 `is_read`/`RemoteOperation`，并覆盖混合位置、同一封去重、独立来信、倒序稳定分页；`:235-242` 覆盖停用账号与仅废纸篓位置不消耗批次。
- AC-0005：TICK-VALID，re_verified。`code_folder.test.tsx:41-154` 覆盖已整理无提示、积压时展示已有记录、打开期间自动出现并消提示、慢刷新缓存立即复用、刷新、重试与加载更早记录。
- AC-0006：TICK-VALID，re_verified。`test_verification_codes.py:168-191,297-359` 覆盖位置失效、账号停用与邮件删除剔除；`code_folder.test.tsx:104-134` 与 `useMailCoreRealtime.test.ts:129-142` 覆盖删除失效及先取消再失效；`app.sessionCache.test.tsx:24-42` 覆盖未授权与重新登录清缓存；明文日志子项仅人工日志检查（见 f0004）。
- AC-0007：TICK-VALID，re_verified。`code_folder.test.tsx:41-81` 覆盖默认遮码、逐候选复制按钮、揭示后数字位于首行且含复制图标；`sidebar_tree.spec.ts:754-812` 与 `full_stack.spec.ts:848-873` 校验大号等宽粗体、窄屏无溢出、来源/收件地址/过期信息可见及刷新恢复遮码。
- AC-0008：TICK-VALID，re_verified。`code_folder.test.tsx:16-39,41-81` 覆盖多码分别复制、保留前导零、失败不回显、原信入口不写剪贴板；`full_stack.spec.ts:845-866` 用真实剪贴板断言复制与 sentinel 不变；`tests/e2e/message_navigation.spec.ts:116-145` 既有用例覆盖打开原信沿用远程图片拦截。

coverage = 8/8

verdict: PASS

## Round 2 (2027-01-01T20:18:40+08:00)

reviewed_scope: 77ca63e70ef44a4f

## Findings

### t0282_test_f0006 - `account.updated` 载荷新增 `account_id` 后既有后端断言未同步，全量测试将红且未归因

- 严重度：important
- 锚点：行为缺陷（测试回归 / 红灯未归因）：`src/mail_core/mail/application/accounts.py:369` 改为输出 `{"account_id": str(acc.id), "sync_enabled": acc.sync_enabled}`，但既有精确载荷断言仍按旧契约比较。
- 位置：`tests/mail_core/test_account_update_lock_order.py:150,167`、`tests/mail_core/test_sidebar_group_scope.py:282-288`；来源变更 `src/mail_core/mail/application/accounts.py:369`
- 问题：上述测试分别断言 `outbox_events[0]["payload"] == {"sync_enabled": False}` 与事件载荷列表等于 `[{"sync_enabled": True}]`／四组 `{"sync_enabled": ...}`，缺少 `account_id` 键会直接失败。两份测试文件未被 diff 修改；`progress.md` 仅记录了靶向 `-k "test_verification_codes or test_accounts_run_in_session_a247 or test_account_credentials_unit"` 的 36 passed（`.scratch/e2e_t0282/backend_tests.log:155` 同显 2284 deselected），未运行或标注全量后端套件回归，也未给载荷变更归因。
- 建议：确认该载荷扩展属于 AC-0006 账号停用缓存过滤所需的契约变更，更新两处旧断言为包含 `account_id` 的新契约（或整体替换为新契约测试并说明理由），并运行全量后端套件确认无其他载荷断言回归；若载荷扩展非预期则回退载荷实现。

### t0282_test_f0007 - 前轮 f0004 修复不彻底：无明文日志断言未包住真实索引路径

- 严重度：minor
- 锚点：AC-0006「验证码不额外写入持久化明文存储或日志」；对应前轮 `t0282_test_f0004` 修不彻底
- 位置：`tests/mail_core/test_verification_codes.py:471-473`（真实索引线程位于 `:437-465`）、`:474`
- 问题：`with caplog.at_level("DEBUG"): assert run_index_batch(get_session_factory()) == 0` 包裹的是已无待索引邮件的空批次，不会进入识别/日志分支；两次处理含明文码 `999999` 的 `_verification_index_loop` 都在 `with` 之外运行。若实现于实际索引路径新增 DEBUG 级明文日志，根 logger 在 `configure_logging` 后为 INFO，`caplog.text` 不会捕获，断言仍通过。`:474` 只检查 ORM 元数据 `Message.__table__.columns`，不能发现迁移或原生 SQL 新增的数据库明文列。
- 建议：用 `caplog.at_level("DEBUG")` 包住真实后台索引等待区间（或直接用 `index_pending` 在 caplog 上下文内处理一条邮件），并查询实际数据库列（`information_schema.columns`）确认除 `has_code`/`code_dirty` 外无验证码明文列。

### t0282_test_f0008 - `code_folder.test.tsx` 共享 queryClient 未重置，新增用例存在顺序依赖与假绿窗口

- 严重度：minor
- 锚点：测试可信（用例隔离）：行为缺陷——测试结果可依赖上一个用例遗留缓存
- 位置：`src/frontend/src/components/code_folder.test.tsx:9-14,54`（缓存常驻来源 `src/frontend/src/components/verification_codes.tsx:86`）
- 问题：Round 2 将查询改为 `gcTime: Infinity`，但 `afterEach` 只做 `cleanup`、`vi.unstubAllGlobals`、store 重置，未清 `queryClient`。`:16-39` 会留下 `id:'one'`、`codes:['001234','002345']` 的缓存页，`:41-81` 的 `waitFor(article 长度 1)` 与 `:61` 的 `.code-digits` 断言可在本用例 fetch 返回前由旧缓存直接满足；`:142-161` 的「暂无验证码」等待也受上一用例缓存影响。
- 建议：在 `afterEach` 增加 `queryClient.clear()`（或至少 `removeQueries({ queryKey: VERIFICATION_CODES_QUERY_KEY })`），保证每个用例从自身 fetch 状态出发。

## 结论

- 前轮 finding 复核：
    - `t0282_test_f0001` 已消除。`src/frontend/src/components/code_folder.test.tsx:104-140` 慢请求改为不监听 abort 的 deferred Promise；`:129` 仍断言 `slowSignal.aborted`，`:132-137` 在取消与新一轮空响应完成后投递旧成功响应 `[first]`，列表保持 0 条，真正覆盖迟到成功响应路径。
    - `t0282_test_f0002` 已消除。`tests/mail_core/test_verification_codes.py:362-390` 覆盖仅修改 `snippet` 触发失效并重识别；`:393-474` 用独立线程两次启动/停止 `_verification_index_loop` 覆盖后台线程与重启续跑，`wait_checked` 校验持久化进度，且 `full_stack.spec.ts:828-832` 由真实 Worker 进程完成未打开目录前的整理。
    - `t0282_test_f0003` 已消除。`tests/e2e/sidebar_tree.spec.ts:828-858` 比对 `.code-digits` 与 `.code-origin strong` 计算字号、断言字重/等宽/对比度 ≥4.5，并在 `dataset.theme='dark'` 与 `article.selected` 态重复断言数字几何完整可见。
    - `t0282_test_f0004` 修不彻底。结构校验已补齐（`test_verification_codes.py:474` 断言模型仅 `has_code`/`code_dirty`），但日志断言仅包裹空批次 `run_index_batch(...) == 0`，未包裹真实索引路径，残余问题另见 `t0282_test_f0007`。
    - `t0282_test_f0005` 已消除。`src/frontend/src/components/Sidebar.test.tsx:1514-1522` 将 `[data-ui="SB12"]` 父级图标纳入互异比较，并断言 `.tree-groups-section` 内无 `SB25`/`SB26` 副本；`sidebar_tree.spec.ts:723` 另校验四类图标互异。
- 改测方向复核：本轮未见迁就实现的改测。新增与修改均为增补/增强：`code_folder.test.tsx`、`Sidebar.test.tsx`、`useMailCoreRealtime.test.ts`、`app.sessionCache.test.tsx`、`sidebar_tree.spec.ts`、`full_stack.spec.ts`、`test_verification_codes.py` 的断言逐项增强；既有 `tests/e2e/full_stack.spec.ts` 把断言拆为数字文本与按钮可见、增加真实剪贴板 sentinel；无删除测试、无 `.skip`/`.only`、无注释断言、无测试内 `eslint-disable`/`@ts-ignore`。唯一未同步的既有测试是 `t0282_test_f0006` 的旧载荷断言，属于未归因红灯而非改测方向。
- 本轮新发现：3 条（1 important、2 minor）。
- 未进表的提示：
    - `.scratch/e2e_t0282/` 证据已更新且与源码时间对应：`backend_tests.log:155` 36 passed（靶向）、`stub_e2e.log:35` 24 passed、`full_stack.log:33` 17 passed；`api_bf0d66dcb501.log` 与 `worker_bf0d66dcb501.log` 未检出 `001234`/`999999`。
    - 前端 `vitest run` 77 文件 773 passed 与 `tsc -b` 结果未归档到 `.scratch/e2e_t0282/`，仅来自 `progress.md` 自述，建议归档输出。
    - `src/frontend/src/components/SettingsModal.tsx:323` 新增删除账号时 `removeQueries(verificationCodes)` 无直接断言；`sidebar_tree.spec.ts` / `Sidebar.test.tsx:1522` 的分组副本断言在分组区渲染完成前执行也可恒为 null，可补等待或显式渲染断言。
- 总体判断：测试轴新增覆盖真实触达组件、后端逻辑与浏览器/真实运行进程，前轮 4 项消除、1 项残余为 minor；但事件载荷变更导致既有后端断言保持红灯且未归因（`t0282_test_f0006` important），当前不可判 PASS。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/Sidebar.test.tsx:1494-1544` 与 `tests/e2e/sidebar_tree.spec.ts:676-752` 覆盖唯一入口、SB12/分类图标互异、无展开按钮、折叠、独占选中及桌面/375px 几何对齐（`stub_e2e.log:23` 通过）。
- AC-0002：TICK-VALID，re_verified。`Sidebar.test.tsx:1524-1543` 覆盖互斥 active 与零写请求；`sidebar_tree.spec.ts:732-740` 覆盖独占选中；`full_stack.spec.ts:735-770` 既有全栈用例覆盖本地发件箱查看、续写、详情返回（`full_stack.log:23`）。
- AC-0003：TICK-VALID，re_verified。`test_verification_codes.py:195-293` 覆盖有效位置/停用账号、新信优先与持久进度；`:362-390` 覆盖摘要变化失效；`:393-474` 覆盖后台线程启停与续跑；`full_stack.spec.ts:828-832` 证明未打开目录前 Worker 已完成识别（`api_bf0d66dcb501.log:814,839` 200）。
- AC-0004：TICK-VALID，re_verified。`test_verification_codes.py:148-191` 覆盖读路径只读、无 `is_read`/`RemoteOperation` 变更、有效位置过滤、同一封去重、独立来信保序分页。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/code_folder.test.tsx:41-102` 覆盖已整理无提示、缓存立即显示与后台刷新更新，`:16-39,163-181` 覆盖失败重试、手动刷新与翻页，`:142-161` 覆盖归档事件触发目录更新后新码自动出现。
- AC-0006：TICK-VALID，re_verified。`code_folder.test.tsx:104-140` 覆盖失败/迟到成功响应不恢复已删记录；`useMailCoreRealtime.test.ts:129-211` 覆盖归档/目录移除/停用/删除判定、缓存过滤与先 cancel 后 invalidate；`app.sessionCache.test.tsx:25-42` 覆盖未授权与重新登录清缓存；`test_verification_codes.py:296-390` 覆盖标题/摘要/正文/删除失效；明文日志断言残余见 `t0282_test_f0007`。
- AC-0007：TICK-VALID，re_verified。`code_folder.test.tsx:41-81` 覆盖默认遮码、揭示后首行数字与复制图标；`sidebar_tree.spec.ts:754-859` 覆盖相对来源字号、WCAG 对比度、深浅色与选中态、360px 窄屏长地址布局；`full_stack.spec.ts:843-873` 覆盖真实浏览器刷新恢复隐藏。
- AC-0008：TICK-VALID，re_verified。`code_folder.test.tsx:16-39,41-81` 覆盖多码分别复制、前导零、失败不回显与原信入口不写剪贴板；`full_stack.spec.ts:845-878` 用真实剪贴板与 sentinel 验证；`tests/e2e/message_navigation.spec.ts:118-145` 覆盖原信不自动放行图片（`stub_e2e.log:5`）。

coverage = 8/8

verdict: FAIL

## Round 3 (2027-01-01T20:40:00+08:00)

reviewed_scope: c2e7de0988533c4b

## Findings

### t0282_test_f0009 - 自动停用账号事件断言只覆盖非 PostgreSQL 假会话分支，生产返回分支未验证

- 严重度：minor
- 锚点：AC-0006「账号停用后，目录更新时剔除对应记录」；事件发射新增于 `src/mail_core/accounts/health.py:97-120`（PostgreSQL `execute(update(...).returning(...))` 分支）与 `:124-135`（回退分支）
- 位置：`tests/mail_core/test_account_health_state_machine.py:34-48,206-223`；对照 `src/mail_core/accounts/health.py:95-120`
- 问题：`test_credential_and_activity_state_machine` 的 `_FakeSession` 只有 `get`/`add`/`flush`，没有 `execute`/`get_bind`，`mark_credential_invalid` 因此走回退分支；生产 PostgreSQL 会话始终走 SQL 返回分支，该分支新增的 `_publish_sync_enabled_change` 没有断言覆盖。若生产分支漏发事件，本用例仍绿，自动停用后前端不会收到 `account.updated{account_id,sync_enabled:false}` 去清理验证码缓存。`reset_credential` 的 `was_disabled` 不发送事件路径同样未断言。
- 建议：在真实 PostgreSQL 会话用例中调用 `mark_credential_invalid`/`reset_credential`，通过 dispatcher 断言 `account.updated` 载荷含 `account_id` 与 `sync_enabled`，覆盖自动停用与重新启用路径。

## 结论

- 前轮 finding 复核：
    - `t0282_test_f0006` 已消除。`tests/mail_core/test_account_update_lock_order.py:150,167` 与 `tests/mail_core/test_sidebar_group_scope.py:282-290` 的精确载荷断言已同步 `account_id`，与 `src/mail_core/mail/application/accounts.py:369` 一致；`tests/mail_core/test_account_health_state_machine.py:214-223` 新增自动停用/恢复事件载荷断言；`.scratch/e2e_t0282/backend_tests_round3.log:168` 92 passed 覆盖 `test_account_update_lock_order`、`test_sidebar_group_scope`、`test_account_health_state_machine`。全量套件因基线无关 `tests/mail_core/test_application_exports.py` 失败并超时（`mail_core/mail/application/search.py:170` 的 `match_contexts` 未在 `src/mail_core/mail/application/__init__.py` 导出，diff 未触及 search 模块），`progress.md` 已记录。
    - `t0282_test_f0007` 已消除。`tests/mail_core/test_verification_codes.py:439-486` 的 `caplog.at_level("DEBUG")` 现包住两段真实 `_verification_index_loop` 线程（含第二条 `999999` 邮件）；`:472-484` 查询 `information_schema.columns` 断言 messages 表仅 `has_code`/`code_dirty` 且全 schema 无 verification/verify 命名列；`:486` 保留 ORM 元数据校验。
    - `t0282_test_f0008` 已消除。`src/frontend/src/components/code_folder.test.tsx:8-14` 的 `afterEach` 增加 `queryClient.clear()` 与 `vi.restoreAllMocks()`（`src/frontend/src/test/render.tsx:27-33` 的 `cleanup()` 本身已清缓存，显式清理为冗余加固，无害）。
    - `t0282_test_f0001` 保持修复：`code_folder.test.tsx:105-141` 延迟成功响应在取消与新一轮空响应完成后 resolve 旧记录，列表保持 0 条且断言 `slowSignal.aborted`。
    - `t0282_test_f0002` 保持修复：`test_verification_codes.py:363-391` 仅改 `snippet` 失效并重识别；`:394-485` 独立线程两次启停 `_verification_index_loop` 校验持久化进度续跑。
    - `t0282_test_f0003` 保持修复：`tests/e2e/sidebar_tree.spec.ts:805-858` 比较 `.code-digits` 与 `.code-origin strong` 计算字号、断言字重/等宽/对比度 ≥4.5，并在 `dataset.theme='dark'` 与 `article.selected` 态复验数字几何（`.scratch/e2e_t0282/stub_e2e.log:33` 通过）。
    - `t0282_test_f0004` 保持修复（并入 f0007 修复）：`test_verification_codes.py:439-486` 日志与数据库列断言均包住真实索引路径。
    - `t0282_test_f0005` 保持修复：`src/frontend/src/components/Sidebar.test.tsx:1514-1524` 将 `[data-ui="SB12"]` 纳入图标互异比较，并在分组文本出现后断言 `.tree-groups-section` 无 `SB25`/`SB26` 副本。
- 改测方向复核：无迁就实现改测。相对 Round 2，`test_account_update_lock_order.py`、`test_sidebar_group_scope.py` 在 Round 2 f0006 授权下同步 AC-0006 所需的 `account_id` 契约，仍为精确相等；`test_account_health_state_machine.py` 新增事件断言；`test_verification_codes.py` 扩展日志/数据库列校验并新增账号删除事件用例；`code_folder.test.tsx` 加固用例隔离；`useMailCoreRealtime.test.ts` 随代码轴 f0006 收窄缓存裁剪语义，新增断言区分归档批次汇总（不裁剪）、逐条 `archive_complete`（裁剪）与 `reconcile_deleted`（不裁剪），均为增强；无删除测试、无 `.skip`/`.only`、无注释断言、无新增测试内 `eslint-disable`/`@ts-ignore`/`# type: ignore`。
- 本轮新发现：1 条（minor）。
- 未进表的提示：
    - 证据完整且时间一致：`.scratch/e2e_t0282/` 日志齐备，均晚于最后源码改动（源码 ≤20:22:22；`frontend_tests.log` 20:23:54、`stub_e2e.log` 20:24:46、`backend_tests_round3.log` 20:36:01、`full_stack.log` 20:37:28、`frontend_tsc.log` 20:37:46）；`api_8cc01a36a44d.log` 与 `worker_8cc01a36a44d.log` 未检出 `001234`/`999999`/`100000`/`100001`，API 日志含 `GET /api/mail/verification-codes` 200（`:787,797,822`）。
    - `tests/mail_core/test_t095_patrol_and_idle_fixes.py`、`tests/mail_core/test_worker_loop.py` 等调用 `mark_credential_invalid` 的模块未纳入本轮 -k 过滤；静态检查未断言事件计数，无破坏迹象。
    - `test_verification_codes.py:472-484` 明文列扫描依赖列名含 `code`/`verification`/`verify`，其他命名（如 `otp`）不在范围内。
- 总体判断：前轮 important 与 minor 均已消除且前轮修复保持有效，受影响既有后端断言已同步并通过靶向回归，真实全栈与 stub 证据支撑 8 条 AC；本轮仅余 1 条 minor（f0009），可 PASS。
- 系统性 follow-up：建议新建 task（标题「补齐 search.match_contexts 应用层导出，修复基线 test_application_exports 失败」；slug `application_search_match_contexts_export`）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/Sidebar.test.tsx:1494-1545` 覆盖唯一入口、SB12/SB13 图标互异、无展开按钮、分组区无副本、独占选中与折叠；`tests/e2e/sidebar_tree.spec.ts:676-752` 在 1200/375 视口校验行高/图标列/文字起点对齐与四图标互异；`tests/e2e/full_stack.spec.ts:837-839` 真实后端校验 SB25/SB26（`.scratch/e2e_t0282/stub_e2e.log:32`、`full_stack.log:26` 通过）。
- AC-0002：TICK-VALID，re_verified。`Sidebar.test.tsx:1524-1545` 断言互斥 active 与无非 GET 请求；`sidebar_tree.spec.ts:732-740` 断言独占选中；`full_stack.spec.ts:735-770` 既有用例覆盖本地发件箱查看、续写、详情返回与零写请求（`.scratch/e2e_t0282/full_stack.log:23`）。
- AC-0003：TICK-VALID，re_verified。`tests/mail_core/test_verification_codes.py:195-293` 覆盖启用账号有效位置、新信/变更优先与持久进度；`:363-391` 覆盖仅摘要变化失效；`:394-485` 覆盖后台线程启停续跑与无明文日志；`full_stack.spec.ts:828-833` 轮询证明未打开目录前 Worker 已完成识别（`.scratch/e2e_t0282/api_8cc01a36a44d.log:787` 200）。
- AC-0004：TICK-VALID，re_verified。`test_verification_codes.py:120-191` 断言目录读返回空且 `has_pending` 为真、无 `is_read`/`RemoteOperation` 变更，覆盖混合位置、同封多位置去重、独立来信、倒序稳定分页、停用账号与仅废纸篓位置排除。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/code_folder.test.tsx:42-82` 覆盖已整理无提示、默认遮码与揭示首行数字；`:84-103` 覆盖慢刷新下缓存立即可见；`:143-162` 覆盖归档完成事件后目录保持打开新码自动出现并消提示；`:17-40,164-182` 覆盖失败重试、手动刷新与加载更早记录。
- AC-0006：TICK-VALID，re_verified。`code_folder.test.tsx:105-141` 覆盖取消与迟到成功响应不恢复已删记录；`src/frontend/src/hooks/useMailCoreRealtime.test.ts:129-224` 覆盖消息删除、目录移除按位置资格过滤、账号停用/删除清缓存、归档完成清理与先取消再失效；`src/frontend/src/app.sessionCache.test.tsx:26-42` 覆盖未授权与重新登录清缓存；`test_verification_codes.py:296-391,489-513` 覆盖变更失效与账号删除事件；`src/frontend/src/components/SettingsModal.test.tsx:649-665` 覆盖删账号清缓存；明文日志与数据库列断言见 `test_verification_codes.py:439-486`。
- AC-0007：TICK-VALID，re_verified。`code_folder.test.tsx:42-82` 覆盖默认隐藏、揭示首行数字与复制图标、恢复隐藏；`sidebar_tree.spec.ts:754-860` 覆盖相对来源字号、字重、等宽、WCAG 对比度、深色与选中态、360px 窄屏长地址布局（`.scratch/e2e_t0282/stub_e2e.log:33`）；`full_stack.spec.ts:843-878` 覆盖真实浏览器刷新恢复遮码。
- AC-0008：TICK-VALID，re_verified。`code_folder.test.tsx:17-40,42-82` 覆盖多码分别复制、前导零、失败不回显与原信入口不写剪贴板；`full_stack.spec.ts:845-866` 用真实剪贴板与 sentinel 验证；`tests/e2e/message_navigation.spec.ts:118-145` 覆盖原信不自动放行图片（`.scratch/e2e_t0282/stub_e2e.log:14`）。

coverage = 8/8

verdict: PASS
