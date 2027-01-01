# Task review t0275（reviewer_focus: 代码）

- task：`t0275_reader_compose_navigation`
- spec：`docs/tasks/t0275_reader_compose_navigation/task.md`
- diff_anchor：`a6548e76ee80dc9a9400354a4d6d2c99a3002ee2`
- target：`git diff a6548e76ee80dc9a9400354a4d6d2c99a3002ee2`
- round：1
- reviewed_at：2027-01-01T11:39:42+08:00

reviewed_scope: 3f7aa6e77c5271da

## Findings

### t0275_code_f0001 - 发件身份首次加载期间点击写信未带入默认身份

- 严重度：important
- 锚点：AC-0007
- 位置：`src/frontend/src/components/composer.tsx:53-61,82-83,99,225-228,254`、`src/frontend/src/components/compose_button.tsx:5-8`
- 问题：全收件箱已配置可用默认发件人，冷启动时延迟 /api/senders 响应，立即点中栏写信。首次 choices 为空，newEditor(undefined) 只在首次挂载运行。请求完成后虽然选项已存在，但草稿 sender_id 仍为空，显示“请选择发件账号”并禁用发送，必须手动再选。
- 建议：新建空白邮件时等待首次身份解析再初始化，或只为尚未选过身份的新稿补齐首次有效身份。不能覆盖用户已编辑草稿或最小化窗口。

### t0275_code_f0002 - 缺失或歧义父标识会扩展到无关分支

- 严重度：important
- 锚点：AC-0014
- 位置：`src/mail_core/mail/application/correspondence.py:119-139`
- 问题：同账号多封独立邮件都引用本地不存在的父标识 P，各自拥有不同 Message-ID。打开任意一封时先将 P 放入 frontier，再按 parent IN (P) 读入所有这些邮件，并继续扩展其子孙。直到 indexed_members 才剔除无效边。返回仅一封，但查询已遍历全部无关关系。重复 Message-ID 产生的歧义边也会触发同样放大。
- 建议：先按自身标识核实同账号唯一性（含待补齐的歧义候选），仅从确认存在且唯一的节点向下查子项。区分需要查证的父标识与可展开的已确认节点。

### t0275_code_f0003 - 标题栏长期约定仍要求主槽省略

- 严重度：minor
- 锚点：上下文区 Finalization
- 位置：`docs/blueprint/conventions.md:22-24`、`src/frontend/src/design-system/components.css:1940-1944`
- 问题：约定仍统一要求主槽省略溢出文本，阅读器标题现需允许换行。任务要求同步此文件，实际 diff 未更新。
- 建议：注明标题例外、窄屏更多操作、会话开关及地址显示边界。

## 结论

- 本轮新发现：3 条。已核对安全、正确性、契约、性能、架构、健壮性与文档，未发现新增凭据泄露、越权或投递协议变更。
- 未进表的提示：净增超阈值文件为前端 src 下的 api/queries.ts 741、components/MessageList.tsx 618、components/MessageReader.tsx 414、components/MessageReader.test.tsx 1676、design-system/components.css 1954，后端 src/mail_core 下 api/mail.py 1225、mail/storage/models.py 648，以及 tests/e2e/full_stack.spec.ts 1049 行。排除生成契约。MessageReader 与 OutboxDetail.act 分支较多，建议按阅读控制、编辑、撤销拆分。
- 总体判断：冷启动发件身份与无效关系遍历未闭环。
- 系统性 follow-up：深页查询及刷新分别已有 t0277、t0279。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。MessageReader.tsx:280-291 标题与操作共行，toolbar.log 两档宽度通过。
- AC-0002：TICK-VALID，re_verified。message_tools.tsx:119-136 保留单封按钮和窄屏更多操作。
- AC-0003：TICK-VALID，re_verified。correspondence.tsx:28-49,66-72 明确选择后派生收件人并确认，correspondence.py:35-45 去重。
- AC-0004：TICK-VALID，re_verified。mailStore.ts:128 默认开启，correspondence.tsx:53-63 排除当前邮件和隔离错误。
- AC-0005：TICK-VALID，re_verified。MessageReader.tsx:209-230 单封操作引用当前选择，展开历史不写列表状态。
- AC-0006：TICK-VALID，re_verified。MessageReader.tsx:298-322 保留地址与精确筛选，verification_codes.py:85-93 过滤不唯一和主地址。
- AC-0007：TICK-VOID，re_verified。composer.tsx:82 冷启动身份尚未返回时永久保留空选择，见 f0001。
- AC-0008：TICK-VALID，re_verified。Sidebar.tsx:941 与 local_outbox.tsx:133-148 使用统一目录与续写、删除入口。
- AC-0009：TICK-VALID，re_verified。composer.tsx:167-184 区分保存和发送，outgoing.py:174-201 检查修订与撤销期限。
- AC-0010：TICK-VALID，re_verified。local_outbox.tsx:112-147 只对可编辑状态开放编辑，历史只读，部分拒收限制地址。
- AC-0011：TICK-VALID，re_verified。local_outbox.tsx:30-41,101-110 仅访问本地出站端点。
- AC-0012：TICK-VALID，re_verified。App.tsx:265,297 分栏，mailStore.ts:130 清空阅读目标，full.log 第 10 例手机查看及续写通过。
- AC-0013：TICK-VALID，re_verified。outgoing.py:74-76 分页前过滤受理，local_outbox.tsx:78-85 按当前选择关闭失效项。
- AC-0014：TICK-VOID，re_verified。历史遮码和原信独立显示成立，但 correspondence.py:127-139 对未确认父标识提前扩展，见 f0002。

coverage = 14 / 14

verdict: FAIL

## Round 2 (2027-01-01T11:47:34+08:00)

reviewed_scope: 0c8ddd1860aa200f

### 结论

- t0275_code_f0001 已消除。`src/frontend/src/components/composer.tsx:60-63` 在新邮件且发件人查询尚未完成时暂缓创建编辑器，已有编辑种子不走等待路径。首次身份选择生效，后续选择更新不重置表单。
- t0275_code_f0002 已消除。`src/mail_core/mail/application/correspondence.py:119-147` 按账号和自身标识收集候选，合并未补齐候选，跳过重复和待解析项。仅确认存在且唯一的标识参与子项查询，缺失父项不再扩展兄弟分支。
- t0275_code_f0003 已消除。`docs/blueprint/conventions.md:22-25` 明确阅读器允许换行、窄屏操作、会话状态及地址规则。
- 本轮新发现为零。已核对正确性、安全、契约、性能、架构、错误处理和文档。首轮文件规模提示仍适用，生成契约除外。定向日志显示分栏和会话场景通过，未重新运行测试或构建。
- 系统性 follow-up 仍由 t0277、t0279 跟进。无未解决阻塞项。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。MessageReader.tsx:280-291 合并标题与操作，components.css:1932-1945 保留换行和首行对齐。
- AC-0002：TICK-VALID，re_verified。message_tools.tsx:119-136 紧凑菜单包含链接、原文及单封动作。
- AC-0003：TICK-VALID，re_verified。correspondence.tsx:28-49,66-72 菜单选择后才派生回复，保留身份与地址确认。
- AC-0004：TICK-VALID，re_verified。mailStore.ts:128 默认开启，correspondence.tsx:53-63 单独展示历史并排除焦点。
- AC-0005：TICK-VALID，re_verified。MessageReader.tsx:209-230 单封操作仅使用当前选择，展开历史没有变更目标。
- AC-0006：TICK-VALID，re_verified。MessageReader.tsx:298-322 保留地址复制与筛选，verification_codes.py:85-93 只确认可信独立别名。
- AC-0007：TICK-VALID，re_verified。MessageList.tsx:395 提供写信按钮，composer.tsx:53-63 新建等待身份解析，恢复已有编辑保留原种子。
- AC-0008：TICK-VALID，re_verified。Sidebar.tsx:941 和 local_outbox.tsx:133-148 统一目录、待发送标识与编辑入口。
- AC-0009：TICK-VALID，re_verified。composer.tsx:168-185 仅显式发送才提交，outgoing.py:174-201 保留版本与撤销期限。
- AC-0010：TICK-VALID，re_verified。local_outbox.tsx:112-147 约束拒收重试，历史只读，未知结果无自动重发。
- AC-0011：TICK-VALID，re_verified。local_outbox.tsx:30-41,101-110 仅访问本地出站端点，远程目录独立。
- AC-0012：TICK-VALID，re_verified。App.tsx:265,297 分栏，mailStore.ts:130 清理定位，stack_targeted.log 记录手机返回与续写成功。
- AC-0013：TICK-VALID，re_verified。outgoing.py:74-76 在分页前排除受理项，local_outbox.tsx:78-85 按当前目标清理详情。
- AC-0014：TICK-VALID，re_verified。correspondence.py:109-147 仅展开确认节点；correspondence.tsx:53-63 历史按原信隔离且遮码，不阻塞原文。

coverage = 14 / 14

verdict: PASS
