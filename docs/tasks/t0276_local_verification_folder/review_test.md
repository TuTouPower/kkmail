# Task review t0276（reviewer_focus: 测试）

- task：`t0276_local_verification_folder`
- spec：`docs/tasks/t0276_local_verification_folder/task.md`
- diff_anchor：`2b8e5f356cb5632464cfafbd7ee1d061dbba874d`
- target：`git diff 2b8e5f356cb5632464cfafbd7ee1d061dbba874d`
- round：1
- reviewed_at：2027-01-01T14:18:49+08:00

reviewed_scope: 7271a9fcd414fd35

## Findings

无。

## 结论

- 改测方向复核：无迁就实现。旧搜索历史、收藏与 24 小时折叠区随规格移除，保留高亮和快筛路径，新增浏览器存储隔离、历史目录与原信往返验证。迁移测试逐段核对旧依赖和新增版本。
- 危险模式扫描：PG 前置条件由隔离数据库运行证据覆盖。组件测试只模拟网络和剪贴板边界，等待按钮后实际点击并核对结果。图片拦截既查 CSP 拒绝原因也查网络层，没有用主动取消伪造成功。未发现跳过关键用例、恒真断言、弱化行为校验或放宽阈值掩盖失败。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：核对实景日志与生产路径，测试支持本轮验收。遵照用户要求未重新运行测试或构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:794,823` 核对两处旧入口消失，桌面与手机均经侧栏进入目录打开邮件。
- AC-0002：TICK-VALID，re_verified。`test_historical_folder_pages_updates_and_mixed_locations` 在实际 PG 中按七类位置构造 30 天前邮件，精确比对结果与停用状态。
- AC-0003：TICK-VALID，re_verified。上述 PG 用例每页两封，跨页标识严格等于去重后的倒序序列。`test_directory_keeps_candidates_separate_across_accounts` 另核对跨账号时间排序。
- AC-0004：TICK-VALID，re_verified。`test_directory_keeps_candidates_separate_across_accounts` 断言收件账号与预计时限，`test_confirmed_alias_requires_unique_visible_match` 检查歧义回退，`code_folder.test.tsx` 验证过期记录仍可复制。
- AC-0005：TICK-VALID，re_verified。`code_folder.test.tsx` 核对点击前零调用、逐个候选复制及失败脱敏。`.scratch/e2e_t0276/expiry.log` 与全栈用例核对系统剪贴板前导零、原信候选及刷新恢复遮码。
- AC-0006：TICK-VALID，re_verified。`code_folder.test.tsx` 覆盖整理中已有结果、完成后翻页、空刷新与失败重试。分批 PG 用例核查 pending 转换，生产查询仅批处理未检查标记。
- AC-0007：TICK-VALID，re_verified。`test_historical_folder_pages_updates_and_mixed_locations` 变更正文、位置及启用状态后重查，核对已读与远端操作表。`.scratch/e2e_t0276/code_pg_final.log` 记录两例 PG 通过。
- AC-0008：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:31` 断言目标地址和正文，实际浏览器运行由 `.scratch/e2e_t0276/stack_final.log` 记录 Chromium 手机尺寸刷新。组件测试覆盖 404 与无错误选中。
- AC-0009：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:794` 注入旧历史、收藏与独立键，完成搜索后确认仅目标键消失。搜索写入与计时路径已删除。
- AC-0010：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:794` 实际快筛后恢复原查询并核对高亮，`test_exact_sender_and_literal_match_context` 与 `MessageList.test.tsx:210` 支撑完整地址与分页顺序。
- AC-0011：TICK-VALID，re_verified。PG 混合位置用例移除和恢复最后有效位置。`tests/e2e/message_navigation.spec.ts:118` 验证垃圾邮件正文、CSP 拒绝及无外联和写请求，`.scratch/e2e_t0276/navigation.log` 两例通过。

coverage = 11 / 11

verdict: PASS

## Round 2 (2027-01-01T14:21:09+08:00)

reviewed_scope: e8fe94bbc729ccdb

### Findings

无。

### 结论

- 前轮 finding 复核：测试轴首轮无发现。代码轴 t0276_code_f0001 已补真实浏览器回归。快筛期间 `App.tsx` 保留目录实例，隐藏时暂停查询。新用例先验证非零滚动，再实际点击快筛和返回，检查第二页目标位于视口内且滚动值精确恢复。`.scratch/e2e_t0276/return_red.log` 显示修复前目标缺失，`return.log` 记录修复后通过。
- 改测方向复核：无迁就实现。新增用例仅模拟接口分页，没有程序设置滚动位置，没有删减原断言。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：核对当前差异、实景记录与断言，定向浏览器回归 1 例通过，定向全栈 3 例通过。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/e2e/full_stack.spec.ts:794,823` 校验旧入口消失，桌面和手机侧栏可进入目录。
- AC-0002：TICK-VALID，re_verified。`test_historical_folder_pages_updates_and_mixed_locations` 在真实 PG 核验七种位置与停用账号。
- AC-0003：TICK-VALID，re_verified。同一 PG 用例逐页比较同时间标识序列，`test_directory_keeps_candidates_separate_across_accounts` 复核不同账号按时间排序。
- AC-0004：TICK-VALID，re_verified。`test_confirmed_alias_requires_unique_visible_match` 与跨账号样例验证地址回退；目录组件用例核对已过期状态，PG 样例验证到期时间。
- AC-0005：TICK-VALID，re_verified。`code_folder.test.tsx` 核对多候选、前导零和拒绝复制，`full_stack.spec.ts:823` 核对剪贴板及刷新遮码。
- AC-0006：TICK-VALID，re_verified。`code_folder.test.tsx` 模拟分批整理、重试、第二页及刷新空集，PG 样例验证批处理完成与标记更新。
- AC-0007：TICK-VALID，re_verified。PG 历史目录用例覆盖正文增补、移除位置、账号启停、未读状态与远端写入表。
- AC-0008：TICK-VALID，re_verified。`.scratch/e2e_t0276/return_stack.log` 对应原信地址与手机刷新场景，组件另核对 404 反馈不误选。
- AC-0009：TICK-VALID，re_verified。`full_stack.spec.ts:794` 使用旧历史及独立存储键，搜索后仅专用键消失。
- AC-0010：TICK-VALID，re_verified。`tests/e2e/message_navigation.spec.ts:147` 精确核对第二页快筛地址、目标可见和滚动值，普通搜索高亮与查询恢复在全栈复验通过。
- AC-0011：TICK-VALID，re_verified。PG 位置增删断言与 `message_navigation.spec.ts:118` 共同核对去重、可见性、垃圾邮件图片 CSP 拦截和零外联。

coverage = 11 / 11

verdict: PASS

## Round 3 (2027-01-01T14:36:37+08:00)

reviewed_scope: 350fa729612d1719

### Findings

无。

### 结论

- 前轮 finding 复核：测试轴无遗留。核查最新冻结提示词、差异及证据，快筛返回的第二页可见性和滚动值断言仍有效。
- 改测方向复核：本轮补齐证据路径，没有迁就实现的改测。
- 本轮新发现：0 条。
- 未进表的提示：无。
- 总体判断：进展记录引用的六个文件均存在且非空，日志场景与通过数量对应。未重跑测试或构建。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`.scratch/e2e_t0276/stack_final.log` 核对桌面与手机入口和两处旧入口移除。
- AC-0002：TICK-VALID，re_verified。`test_historical_folder_pages_updates_and_mixed_locations` 检查 30 天前来信、目录范围和账号停用。
- AC-0003：TICK-VALID，re_verified。历史目录 PG 用例按两封一页核对完整标识序列，跨账号用例核对倒序。
- AC-0004：TICK-VALID，re_verified。跨账号与别名用例核对收件地址，`.scratch/e2e_t0276/expiry.log` 记录期限提示与目录场景。
- AC-0005：TICK-VALID，re_verified。`code_folder.test.tsx` 核对多候选选择、复制拒绝与前导零，`full_stack.spec.ts:823` 核实刷新遮码。
- AC-0006：TICK-VALID，re_verified。目录组件测试覆盖分批整理、读取失败重试、分页与刷新后空集，PG 用例检查待处理状态。
- AC-0007：TICK-VALID，re_verified。`.scratch/e2e_t0276/code_pg_final.log` 对应触发器及跨账号验证，检查正文变化、账号重启用、已读及远程操作。
- AC-0008：TICK-VALID，re_verified。`.scratch/e2e_t0276/return_stack.log` 核对桌面及手机原信定位，组件检查 404 反馈。
- AC-0009：TICK-VALID，re_verified。`full_stack.spec.ts:794` 预置历史和收藏，搜索后检查独立键保留及专用键清除。
- AC-0010：TICK-VALID，re_verified。`.scratch/e2e_t0276/return.log` 与 `message_navigation.spec.ts:147` 核实第二页快筛退出后目标在视口且滚动值相同，普通搜索回归通过。
- AC-0011：TICK-VALID，re_verified。PG 混合位置用例核对移出和移回，`.scratch/e2e_t0276/navigation.log` 对应 CSP 拒绝、无图片外联与无写操作。

coverage = 11 / 11

verdict: PASS
