# Task review t0276（reviewer_focus: 代码）

- task：`t0276_local_verification_folder`
- spec：`docs/tasks/t0276_local_verification_folder/task.md`
- diff_anchor：`2b8e5f356cb5632464cfafbd7ee1d061dbba874d`
- target：`git diff 2b8e5f356cb5632464cfafbd7ee1d061dbba874d`
- round：1
- reviewed_at：2027-01-01T14:18:40+08:00

reviewed_scope: 7271a9fcd414fd35

## Findings

### t0276_code_f0001 - 从验证码目录进入发件人快筛后返回丢失位置和分页

- 严重度：important
- 锚点：AC-0010，退出快筛恢复原查询与位置。
- 位置：`src/frontend/src/components/MessageReader.tsx:308-310`、`src/frontend/src/components/MessageList.tsx:431-436`、`src/frontend/src/App.tsx:268`、`src/frontend/src/components/verification_codes.tsx:41-51`。
- 问题：在验证码目录滚动到第二页，打开邮件后选「查看该地址的来信」，再点击「返回之前的列表」。第一次切换卸载 CodeFolder，gcTime 为零，已加载页被清除。返回时滚动值只存到即将卸载的 MessageList 的 restoreScroll；新挂载的 CodeFolder 不读取此位置也不恢复页数，只能回到首屏顶部。普通列表内快筛不涉及组件替换，不能覆盖这条路径。
- 建议：在本次快筛临时状态保留目录页范围和滚动位置或可见邮件锚点。返回时恢复所需结果后定位，离开该流程清理状态。不要持久化明文码。

## 结论

- 本轮新发现：1 条。
- 未进表的提示：净增且超阈值的文件为 `src/frontend/src/components/Sidebar.tsx` 1193 行、`src/frontend/src/design-system/components.css` 1972 行、`src/mail_core/api/mail.py` 1233 行、`src/mail_core/mail/storage/models.py` 652 行、`tests/e2e/full_stack.spec.ts` 1063 行。生成的 OpenAPI 和类型不计。按函数分开估算，CodeFolder 的提示和分页渲染约 CC 11，宜拆分。大型 App 和 Sidebar 的导航分支可收敛。
- 审阅边界：已查安全、正确性、契约与迁移、查询与资源、分层、失败处理和长期文档，并核对 `.scratch/e2e_t0276/stack_final.log`、`navigation.log`、`expiry.log`。接口使用分页和 no-store，新增索引只存有无码提示，未发现新明文码库、注入或权限旁路。未运行测试和构建。
- 总体判断：验证码快筛往返仍丢失阅读位置，待修复。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。Sidebar.tsx:977 和 App.tsx:268 在所有账号下挂载独立目录，原两个折叠区已移除。
- AC-0002：TICK-VALID，re_verified。verification_codes.py:112-118 使用当前有效位置和启用账号，没有时间窗口。
- AC-0003：TICK-VALID，re_verified。verification_codes.py:112-127 由 EXISTS 去重，按时间和标识倒序翻页，单独处理空时间。
- AC-0004：TICK-VALID，re_verified。verification_codes.py:128-139 限定所属账号和可信别名，verification_codes.tsx:88-94 有明确期限才标记。
- AC-0005：TICK-VALID，re_verified。verification_codes.tsx:12-27 按点击复制原字符串，多候选分列且失败不回显，提取逻辑复用 \_extract。
- AC-0006：TICK-VALID，re_verified。verification_codes.py:97-106 仅扫描未处理批次，verification_codes.tsx:81-87 分离整理、加载、失败与空集。
- AC-0007：TICK-VALID，re_verified。20270101_0006_verification_index.py 的触发器使正文或元数据变更后重新识别，当前目录读取不提交邮件写操作。
- AC-0008：TICK-VALID，re_verified。verification_codes.tsx:52-65 按原信 ID 定位并取消上一请求，校验结果后设置阅读目标，失败提示可见。
- AC-0009：TICK-VALID，re_verified。main.tsx:10 仅移除 mail-search-tools，历史及收藏写入逻辑随组件删除。
- AC-0010：TICK-VOID，re_verified。MessageList.tsx:431-436 返回验证码目录时丢弃仅属于普通列表的滚动恢复引用，见 t0276_code_f0001。
- AC-0011：TICK-VALID，re_verified。verification_codes.py:112-118 每次按活动位置过滤，navigation.log 的垃圾邮件场景验证图片受 CSP 拦截。

coverage = 11 / 11

verdict: FAIL

## Round 2 (2027-01-01T14:21:07+08:00)

reviewed_scope: e8fe94bbc729ccdb

### 结论

- t0276_code_f0001 已消除。`src/frontend/src/App.tsx:269-270` 保留验证码目录实例，快筛期间只隐藏该栏。`src/frontend/src/components/verification_codes.tsx:40-49,68-72` 停止自动拉取、取消原信定位并释放导航按钮引用。返回时恢复原目录及滚动容器。`tests/e2e/message_navigation.spec.ts:147-167` 记录第二页滚动值并核对返回位置，`.scratch/e2e_t0276/return.log` 记录通过。
- 本轮新发现：0 条。复核导航切换、查询生命周期和权限边界，未见新增阻断。过大文件及复杂度提示同首轮，生成契约排除。仅静态核查，未重跑测试和构建。
- 总体判断：11 项验收成立。系统性 follow-up 无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。Sidebar.tsx:977 和 App.tsx:269 提供所有账号下的验证码入口，普通列表已移除旧折叠区。
- AC-0002：TICK-VALID，re_verified。verification_codes.py:112-118 按启用账号及有效目录查询全部历史。
- AC-0003：TICK-VALID，re_verified。verification_codes.py:112-127 以 EXISTS 去重并用时间与唯一标识作稳定游标。
- AC-0004：TICK-VALID，re_verified。verification_codes.py:128-139 校验所属账号与别名，verification_codes.tsx:88-95 仅展示有依据的过期时间。
- AC-0005：TICK-VALID，re_verified。verification_codes.tsx:12-27 按候选提供明确复制动作，保留前导零，失败提示不泄码。
- AC-0006：TICK-VALID，re_verified。verification_codes.py:97-106 只补未识别批次，verification_codes.tsx:84-87 区分加载、整理、错误和空集。
- AC-0007：TICK-VALID，re_verified。20270101_0006_verification_index.py 的触发器使变更内容重新识别，目录请求不改变远端或已读状态。
- AC-0008：TICK-VALID，re_verified。verification_codes.tsx:53-65 核实邮件标识，失效时提示，return_stack.log 记录桌面与手机恢复原信成功。
- AC-0009：TICK-VALID，re_verified。main.tsx:10 清理专属旧记录，原写入逻辑已删除。
- AC-0010：TICK-VALID，re_verified。App.tsx:269-270 和 MessageList.tsx:431-436 分别保留验证码目录位置和普通搜索返回路径，第二页浏览器实测通过。
- AC-0011：TICK-VALID，re_verified。verification_codes.py:112-118 依当前有效位置判断，navigation.log 记录垃圾邮件图片拦截验证通过。

coverage = 11 / 11

verdict: PASS

## Round 3 (2027-01-01T14:36:28+08:00)

reviewed_scope: 350fa729612d1719

### 结论

- t0276_code_f0001 保持修复。App.tsx:269 保留目录，verification_codes.tsx:43 暂停隐藏栏请求，MessageList.tsx:435 恢复原始视图。
- 已独立核对 progress.md 的黑盒路径。目录 `.scratch/e2e_t0276/` 下 return.log、return_stack.log、stack_final.log、expiry.log、navigation.log、code_pg_final.log 均非空，分别记录 1、3、3、2、2、2 例通过。新指纹与本轮提示一致。
- 本轮新增发现 0 条。证据路径调整不改变既有功能，静态复验未发现新风险。规模提示同首轮，未重跑测试或构建。系统性 follow-up 无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。Sidebar.tsx:977 和 App.tsx:269 提供所有账号下的验证码入口，普通列表已移除旧折叠区。
- AC-0002：TICK-VALID，re_verified。verification_codes.py:112-118 按启用账号及有效目录查询全部历史。
- AC-0003：TICK-VALID，re_verified。verification_codes.py:112-127 以 EXISTS 去重并用时间与唯一标识作稳定游标。
- AC-0004：TICK-VALID，re_verified。verification_codes.py:128-139 校验所属账号与别名，verification_codes.tsx:88-95 仅展示有依据的过期时间。
- AC-0005：TICK-VALID，re_verified。verification_codes.tsx:12-27 按候选提供明确复制动作，保留前导零，失败提示不泄码。
- AC-0006：TICK-VALID，re_verified。verification_codes.py:97-106 只补未识别批次，verification_codes.tsx:84-87 区分加载、整理、错误和空集。
- AC-0007：TICK-VALID，re_verified。20270101_0006_verification_index.py 的触发器使变更内容重新识别，目录请求不改变远端或已读状态。
- AC-0008：TICK-VALID，re_verified。verification_codes.tsx:53-65 核实邮件标识，失效时提示，return_stack.log 记录桌面与手机恢复原信成功。
- AC-0009：TICK-VALID，re_verified。main.tsx:10 清理专属旧记录，原写入逻辑已删除。
- AC-0010：TICK-VALID，re_verified。App.tsx:269-270 和 MessageList.tsx:431-436 分别保留验证码目录位置和普通搜索返回路径，第二页浏览器实测通过。
- AC-0011：TICK-VALID，re_verified。verification_codes.py:112-118 依当前有效位置判断，navigation.log 记录垃圾邮件图片拦截验证通过。

coverage = 11 / 11

verdict: PASS
