# Task review t0257（reviewer_focus: 代码）

- task：`t0257_reply_forward`
- spec：`docs/tasks/t0257_reply_forward/task.md`
- diff_anchor：`ca7e49a93ba00e6a13dab4e5b525b0a444b63503`
- target：`git diff ca7e49a93ba00e6a13dab4e5b525b0a444b63503`
- round：1
- reviewed_at：2026-12-30T12:26:14+08:00

reviewed_scope: 99987a8c18d100e3

## Findings

### t0257_code_f0001 - 部分归档成功时转发静默漏附件

- 严重度：critical
- 锚点：AC-0004
- 位置：`src/mail_core/mail/application/correspondence.py:123`、`src/mail_core/blobs/archive.py:273`、`src/mail_core/blobs/archive.py:308`
- 问题：原信带一个正常 PDF、一个超过归档上限的文件。归档跳过后者并记录解析错误。前者存在时附件列表非空，转发只复制 PDF，缺失列表为空。另一个入口是带 Content-ID 且明确声明 attachment 的普通文件，归档标为 inline 后同样静默跳过。
- 建议：转发核对原文附件清单与已归档部分，优先尊重明确的 attachment 声明。无法确认完整时提示并要求明确移除。

### t0257_code_f0002 - 附件个数超限导致转发异常

- 严重度：important
- 锚点：AC-0004
- 位置：`src/mail_core/mail/application/correspondence.py:138`、`src/mail_core/mail/application/outgoing.py:45`
- 问题：101 个各 1 KiB 的普通文件均通过字节预算，构造 Draft 超过 100 个文件上限，接口抛校验异常，无法确认移除。
- 建议：复制前同步检查数量上限，超出文件进入缺失确认清单。

### t0257_code_f0003 - 损坏文件中断会话及转发

- 严重度：important
- 锚点：AC-0004、AC-0005
- 位置：`src/mail_core/mail/application/correspondence.py:80`、`src/mail_core/mail/application/correspondence.py:141`、`src/mail_core/blobs/crypto.py:21`、`src/mail_core/blobs/store.py:197`
- 问题：BlobIntegrityError 继承自 BlobCryptoError，后者直接继承 Exception。附件摘要校验失败逃逸异常处理，无法提示移除。任一无关历史信首块无法解密时，同账号每次会话查询都会失败。
- 建议：按单个附件或原文捕获存储异常，附件标记不可读，历史信隔离降级。回复时若无法核实 Reply-To，明确告知用户。

### t0257_code_f0004 - 冲突标识被当成缺失标识回填

- 严重度：important
- 锚点：AC-0006
- 位置：`src/mail_core/mail/application/correspondence.py:67`、`src/mail_core/mail/application/correspondence.py:79`、`src/mail_core/providers/imap.py:663`
- 问题：原信包含两个不同 Message-ID，IMAP 元数据只取首个。原文解析返回 None，随后 own or fallback 恢复首个 ID，另一封引用该 ID 的信被误并。重复 References 字段也会被拼接后只取末项。
- 建议：区分缺失与冲突，冲突时禁止回填或建立对应边。

### t0257_code_f0005 - 引用文字触发编辑器指令解析

- 严重度：important
- 锚点：AC-0003
- 位置：`src/mail_core/mail/application/correspondence.py:26`、`src/mail_core/mail/application/outgoing.py:59`
- 问题：原文写有 `![图](cid:part1)` 或 `[说明](./file)`，引用仅增加行首 >，发送时被识别为编辑器图片或链接并报错。用户仅添加回复文字无法发送。
- 建议：引用文字进入编辑器时转义标记，发送渲染保留原始文字。

### t0257_code_f0006 - 每次打开会话同步读取全账号原文报头

- 严重度：important
- 锚点：行为缺陷，大邮箱反复触发全量磁盘读取
- 位置：`src/mail_core/mail/application/correspondence.py:47`、`src/mail_core/mail/application/correspondence.py:104`
- 问题：每次请求在数据库会话内逐封读取解密原文首块。5000 封不同原文按固定顺序扫描时，4096 项 LRU 从第二次扫描起仍逐项淘汰即将访问的缓存，每次都重新读取全部 5000 个文件，即使只看两封关联信。
- 建议：归档时保存可检索的关系，已有原文分批补齐，阅读请求仅查询同账号关联成员。

### t0257_code_f0007 - 逐附件重复查询数据库

- 严重度：important
- 锚点：行为缺陷，多附件转发产生 N+1 查询
- 位置：`src/mail_core/mail/application/correspondence.py:132`、`src/mail_core/blobs/access.py:59`、`src/mail_core/blobs/access.py:64`
- 问题：详情查询已获取附件清单，复制时每个文件再次加载附件和 Blob。100 个独立文件在冷会话内会额外查询 100 个 Blob，并可能重查 100 个附件。
- 建议：按原信批量加载附件和 Blob，保留逐文件摘要及路径校验。

### t0257_code_f0008 - 新接口成功响应缺少类型契约

- 严重度：minor
- 锚点：契约与类型
- 位置：`src/mail_core/api/outgoing.py:146`、`src/frontend/src/components/correspondence.tsx:10`
- 问题：成功响应 schema 为空，前端手写两套响应类型，字段变更无法通过生成契约核验。
- 建议：声明草稿结果与会话条目数组响应模型，前端复用生成类型。

## 结论

- 本轮新发现：8 条。已静态核对安全、正确性、契约、性能、架构、异常处理与文档规格。未运行测试或发信。
- 未进表的提示：`src/frontend/src/components/MessageReader.tsx` 434 行、`tests/e2e/full_stack.spec.ts` 733 行，均净增。生成的 OpenAPI 和 TypeScript 契约不计规模。手算新增 derive、\_forward_files 约 10–14 个分支路径，建议拆分。原有 MessageReader、Write 分支较多。测试枚举和生成代码不计复杂度。
- 总体判断：存在附件静默遗漏、冲突误并和异常隔离缺陷，阻断通过。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/mail_core/mail/application/correspondence.py:40` 优先回复地址，普通回复无附件，`src/frontend/src/components/correspondence.tsx:41` 确认目标。
- AC-0002：TICK-VALID，re_verified。`src/mail_core/mail/application/correspondence.py:152` 排除账号及已确认别名，按 To、Cc 去重，提供身份提示。
- AC-0003：TICK-VOID，re_verified。f0005 所列普通引用文字会阻止提交。
- AC-0004：TICK-VOID，re_verified。f0001 至 f0003 覆盖遗漏、数量超限和损坏附件。
- AC-0005：TICK-VOID，re_verified。f0003 所列无关损坏原文阻断正常会话展示。
- AC-0006：TICK-VOID，re_verified。f0004 所列冲突标识仍可建边。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/correspondence.tsx:25` 独立查询，以当前邮件 ID 隔离，未改列表、选择或单封操作。
- AC-0008：TICK-VALID，re_verified。`src/mail_core/mail/application/correspondence.py:103` 对新旧本地原文走同一读取路径，缺原文时保留元数据，不改变同步流程。

coverage = 8 / 8

verdict: FAIL

## Round 2 (2026-12-30T12:36:16+08:00)

reviewed_scope: c3cdfe6158d38b73

## Findings

### t0257_code_f0009 - 并发历史会话回填反向持锁

- 严重度：important
- 锚点：AC-0005，同账号不同会话并发打开时可能失败
- 位置：`src/mail_core/mail/application/correspondence.py:103`、`src/mail_core/api/outgoing.py:165`
- 问题：同账号仅 A、B 两封待回填。两个标签页同时打开 A 和 B，分别优先更新各自焦点，在同一事务中再更新对方已锁定的记录。PostgreSQL 检测死锁后终止一个事务，阅读器显示会话读取失败。
- 建议：保留焦点优先选择批次，按固定 ID 顺序锁定并批量回填，避免逐封更新时交叉持锁。

### t0257_code_f0010 - 回填批次外的冲突历史原文临时误并

- 严重度：important
- 锚点：AC-0006
- 位置：`src/mail_core/mail/application/correspondence.py:103`、`src/mail_core/mail/application/correspondence.py:114`
- 问题：当前信明确引用 A，历史原文同时声明 A、B 两个 Message-ID，元数据取 A。若该原文之前还有 32 封待回填，首轮查询直接以空报头和元数据 A 建边。原文在后续批次才被判冲突，已展示的错误关联又消失。
- 建议：已有原文但关系待核验的邮件暂不参与建边，元数据标识只用于排除可能的重复冲突。区分无原文和待回填。

### t0257_code_f0011 - 转发附件处理分支集中

- 严重度：minor
- 锚点：可维护性，新增函数圈复杂度
- 位置：`src/mail_core/mail/application/correspondence.py:126`
- 问题：\_forward_files 合并旧版 MIME 复核、附件读取和预算校验。仅计 10 个 if、3 个显式循环、2 个 except 和基数，CC 已约 16。
- 建议：将旧版 MIME 声明核实提取为独立函数。

## 结论

- f0001 已消除。archive.py:308 尊重明确附件声明，correspondence.py:131、138 对解析不完整和旧 CID 文件单独处理。
- f0002 已消除。correspondence.py:157 限制附件数量，多余文件进入确认列表。
- f0003 已消除。correspondence.py:59、169 捕获 BlobCryptoError 并降级。
- f0004 已消除。reply_links.py:20、23 拒绝重复报头。新引入的批次外遗漏见 f0010。
- f0005 已消除。correspondence.py:27 转义引用，outgoing.py:26、75、96 识别转义并还原。
- f0006 已消除。archive.py:361 持久化关系，correspondence.py:103 限制旧原文读取。每次仍扫描账号关系元数据。
- f0007 已消除。correspondence.py:133 批量关联附件与 Blob。
- f0008 已消除。api/outgoing.py:163 声明响应联合类型，correspondence.tsx:11 使用生成类型。
- 本轮新发现：3 条。已静态复核安全、正确性、契约、性能、架构、异常和文档规格，未运行测试或发信。
- 未进表的提示：净增文件包括 `src/frontend/src/components/MessageReader.tsx` 434 行、`src/frontend/src/components/MessageReader.test.tsx` 1637 行、`src/mail_core/blobs/archive.py` 1107 行、`src/mail_core/mail/storage/models.py` 643 行、`tests/e2e/full_stack.spec.ts` 733 行。生成契约和纯测试枚举排除。relation、derive 手算 CC 约 10 以上。
- 总体判断：回填并发及未核验关系阻断通过。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。correspondence.py:41 选择目标，correspondence.tsx:36 提示不可核验或改变的地址。
- AC-0002：TICK-VALID，re_verified。correspondence.py:180 排除确认身份，correspondence.tsx:38 保护主地址。
- AC-0003：TICK-VALID，re_verified。outgoing.py:81 按可用父标识设置回复报头，引用转义见 f0005。
- AC-0004：TICK-VALID，re_verified。correspondence.py:126 处理数量、额度及不可读文件，correspondence.tsx:34 先确认再移除。
- AC-0005：TICK-VOID，re_verified。f0009 的并发更新可阻断正常会话展示。
- AC-0006：TICK-VOID，re_verified。f0010 的未回填历史信可被错误关联。
- AC-0007：TICK-VALID，re_verified。correspondence.tsx:20 查询与当前选择隔离，未改变搜索排序或单封操作。
- AC-0008：TICK-VALID，re_verified。archive.py:361 与 correspondence.py:106 共用关系提取逻辑，新旧原文均可建边。

coverage = 8 / 8

verdict: FAIL

## Round 3 (2026-12-30T12:38:26+08:00)

reviewed_scope: b5d4303bb0ecf454

## Findings

无新增发现。

## 结论

- f0009 已消除。`src/mail_core/mail/application/correspondence.py:114` 选取回填批次时锁定正文行并跳过其他事务已锁行，两个回填事务不再反向等待。
- f0010 已消除。`src/mail_core/mail/application/correspondence.py:102` 隔离尚未核验的原文，同时排除可能重复的元数据标识。
- f0011 已消除。`src/mail_core/mail/application/correspondence.py:136` 独立核实历史附件声明，主流程不再嵌套原文解析。
- 首轮各项复核仍成立。f0001 见 correspondence.py:161、167，f0002 见 :172，f0003 见 :59、184，f0004 见 reply_links.py:20、23，f0005 见 outgoing.py:26、75、96，f0006 见 archive.py:361 和 correspondence.py:114，f0007 见 correspondence.py:163，f0008 见 api/outgoing.py:163。
- 本轮新发现：0 条。静态核对安全、正确性、接口与迁移、性能、架构、异常处理和规格一致性。未运行测试或发信。
- 未进表的提示：净增文件含 `src/frontend/src/components/MessageList.test.tsx` 1311 行、`src/frontend/src/components/MessageReader.test.tsx` 1634 行、`src/frontend/src/components/MessageReader.tsx` 434 行、`src/mail_core/blobs/archive.py` 1107 行、`src/mail_core/mail/storage/models.py` 643 行、`tests/e2e/full_stack.spec.ts` 733 行。生成契约及测试参数枚举排除。relation、derive、\_forward_files 手算分支路径仍超过 10。会话读取会扫描本账号关系元数据，旧原文每批最多读取 32 封，历史尚未补齐时允许分段。
- 总体判断：现有阻断均已消除。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。correspondence.py:41、199 选择指定地址或发件人，仅转发带附件。correspondence.tsx:37 展示变更目标。
- AC-0002：TICK-VALID，re_verified。correspondence.py:30、195 排除确认身份并去重，correspondence.tsx:38 显示主地址并确认。
- AC-0003：TICK-VALID，re_verified。correspondence.py:27、207 构造可编辑文字，outgoing.py:81 仅在父标识可用时添加回复报头。
- AC-0004：TICK-VALID，re_verified。correspondence.py:26、156 过滤私有链接并校验附件，correspondence.tsx:34 要求确认缺失文件。
- AC-0005：TICK-VALID，re_verified。correspondence.py:114、128 隔离并发回填，按账号与时间展示成员，correspondence.tsx:55 支持切换及折叠。
- AC-0006：TICK-VALID，re_verified。reply_links.py:20 拒绝冲突，correspondence.py:80、98 排除重复、未核实关系并以已访问集合消除循环。
- AC-0007：TICK-VALID，re_verified。correspondence.tsx:20、33 独立使用邮件 ID 并核对选择，未改变普通列表、排序或操作目标。
- AC-0008：TICK-VALID，re_verified。archive.py:361 和 correspondence.py:117 共用新旧原文关系解析，缺失历史按批分段。

coverage = 8 / 8

verdict: PASS
