# Task review t0253（reviewer_focus: 代码）

- task：`t0253_basic_composer`
- spec：`docs/tasks/t0253_basic_composer/task.md`
- diff_anchor：`6b8c49742b596dcebbbee230eb99d78a4c78adab`
- target：`git diff 6b8c49742b596dcebbbee230eb99d78a4c78adab`
- round：1
- reviewed_at：2026-12-30T12:04:41+08:00

reviewed_scope: a89cb3f5fd3c1331

## Findings

### t0253_code_f0001 - 旧保存响应把新输入标为已保存

- 严重度：important
- 锚点：AC-0009
- 位置：`src/frontend/src/components/composer.tsx:141-164`
- 问题：保存 A 期间输入 B，A 在 B 防抖期内返回，界面无条件显示已保存。若 B、C 都等待 A，两者会同时继续并使用相同修订号，触发本窗口自身冲突。
- 建议：串行写入，合并尚未发起的快照，只对当前快照确认已保存，保留失败重试入口。

### t0253_code_f0002 - 上传失败无法逐文件重试

- 严重度：important
- 锚点：AC-0005
- 位置：`src/frontend/src/components/composer.tsx:144-149`、`src/frontend/src/components/composer.tsx:247`
- 问题：两份新增文件共用一次 PUT，任一失败后，任一重试按钮仍发送全部未保存文件。单独重试仅覆盖浏览器本地读取错误。已上传文件也因保留 data 在随后正文保存失败时出现重试上传。
- 建议：按文件跟踪上传及重试状态，成功项复用草稿内引用。

### t0253_code_f0003 - 删除插图后正文和附件引用不同步

- 严重度：important
- 锚点：AC-0005
- 位置：`src/frontend/src/components/composer.tsx:244-249`、`src/mail_core/mail/application/outgoing.py:171`
- 问题：在正文删除图片标记仍占用额度，提交时报位置错误。把标记文字从“图片”改成“照片”后点击移除，精确字符串替换失效，正文留下失效引用。
- 建议：按图片 ID 双向同步最后一个正文引用与附件移除操作。

### t0253_code_f0004 - 撤销入口在截止后仍可点击

- 严重度：important
- 锚点：AC-0013
- 位置：`src/frontend/src/components/composer.tsx:42`、`src/frontend/src/components/composer.tsx:85`、`src/mail_core/api/outgoing.py:117`
- 问题：最后一次轮询返回 waiting 后即使服务端已开始提交，下一次成功刷新前仍提供撤销，断网时持续显示，点击只能失败。
- 建议：按服务端 due_at 定时失效，保留服务端行锁和期限检查。

### t0253_code_f0005 - 直接重试拒收地址返回重复发送

- 严重度：important
- 锚点：AC-0016
- 位置：`src/frontend/src/components/composer.tsx:57-62`、`src/frontend/src/components/composer.tsx:143`、`src/mail_core/api/outgoing.py:99`
- 问题：打开部分拒收记录，界面过滤为被拒地址后直接发送。初始对象与 saved 相同，跳过保存，后端因状态仍为 partial 返回 409。全部拒收后未修改内容重试同样失败。
- 建议：显式建立可提交的重试草稿，服务端继续限定拒收地址集合。

### t0253_code_f0006 - 重试改写原受理结果并保留过期拒收名单

- 严重度：important
- 锚点：AC-0016、AC-0019、AC-0021
- 位置：`src/mail_core/api/outgoing.py:66-70`、`src/mail_core/mail/application/outgoing.py:217-219`、`src/frontend/src/components/composer.tsx:84`
- 问题：A 已受理、B 拒收，编辑 B 重试内容后自动保存把原记录变为草稿，发件箱失去先前结果。重试成功后仍展示“服务商已受理”和“拒收 B”，无远端副本时无法核对。
- 建议：保留原始提交结果，重试使用独立草稿，区分允许重试集合和当次拒收结果。

### t0253_code_f0007 - 链接被相邻标点或长度改变含义

- 严重度：important
- 锚点：AC-0003、AC-0008
- 位置：`src/frontend/src/lib/composer.ts:49-53`、`src/mail_core/mail/application/outgoing.py:26`、`src/mail_core/mail/application/outgoing.py:58`
- 问题：正文以英文感叹号结束，紧接着插入 HTTP 链接，生成的标记被判为缺失图片。选中 501 个普通字符插入链接也可通过前端，服务端只输出字面标记。
- 建议：统一链接、图片和文本边界处理，明确转义规则，前后端采用一致的标签长度限制。

### t0253_code_f0008 - 发件箱轮询加载所有历史正文

- 严重度：minor
- 锚点：性能与资源
- 位置：`src/mail_core/api/outgoing.py:38`、`src/frontend/src/components/composer.tsx:42`
- 问题：每 2.5 秒全量加载两类记录及完整 JSONB，含每封最多 25 万字符正文，随后仅取摘要。历史记录增多后内存和 DB 传输持续增长。
- 建议：数据库投影摘要并按状态分页，限制轮询范围。

### t0253_code_f0009 - 发件接口缺失响应类型

- 严重度：minor
- 锚点：公开接口契约
- 位置：`src/mail_core/api/outgoing.py:35`、`src/frontend/src/api/generated/schema.ts:3501`、`src/frontend/src/lib/composer.ts:5`
- 问题：生成的成功响应为 unknown，前端手写类型漏掉 due_at，无法检查摘要契约。
- 建议：声明响应模型并复用生成类型。

### t0253_code_f0010 - 文件保存和发送预检分支过多

- 严重度：minor
- 锚点：圈复杂度
- 位置：`src/mail_core/mail/application/outgoing.py:115`、`src/mail_core/mail/application/outgoing.py:154`
- 问题：按分支、短路和推导式估算，store_files 与 prepare 分别约 16、18。
- 建议：拆出单文件校验与组装。

### t0253_code_f0011 - 写信与列表组件集中处理多个状态

- 严重度：minor
- 锚点：圈复杂度
- 位置：`src/frontend/src/components/composer.tsx:27`、`src/frontend/src/components/composer.tsx:115`
- 问题：Composer 和 Write 各自 JSX 条件、短路和分支按提示词估算均达到 15，列表状态、编辑、上传与提交条件交织。
- 建议：拆出列表、编辑表单和附件状态展示。

## 结论

- 本轮新发现：11 条。
- 未进表的提示：净增且超行数阈值的文件为 `src/frontend/src/components/Sidebar.tsx` 1192 行、`src/mail_core/db/baseline.py` 481 行、`src/mail_core/mail/storage/models.py` 642 行、`tests/e2e/full_stack.spec.ts` 716 行。排除自动生成的 OpenAPI 与类型。save、build_mail、deliver 分支估算分别为 12、11、10。安全、正确性、接口、性能、架构、健壮性、文档与规格均已扫描，测试覆盖由测试评审负责。
- 总体判断：保存确认、附件操作、正文链接、撤销和拒收重试仍有阻断问题。
- 系统性 follow-up：无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:68` 最小化复用编辑实例，手机全屏见 `src/frontend/src/components/composer.css:22`。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/lib/composer.ts:22` 拆分地址并跨栏去重，`src/mail_core/accounts/submission.py:71` 复验信封。
- AC-0003：TICK-VOID，re_verified。`src/mail_core/mail/application/outgoing.py:26` 链接标记长度与相邻标点问题见 f0007。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:178` 提醒可跳过，提交后进入发件箱。
- AC-0005：TICK-VOID，re_verified。`src/frontend/src/components/composer.tsx:247` 重试与图片移除问题见 f0002、f0003。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:164` 汇总所有关联文件并按严格大于判断，`src/frontend/src/components/composer.tsx:258` 上传中禁发。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:131` 按当前账号重算，255 行显示超额字节。
- AC-0008：TICK-VOID，re_verified。`src/mail_core/mail/application/outgoing.py:89` 按草稿文件生成 CID，但 f0007 中合法链接不能正确呈现。
- AC-0009：TICK-VOID，re_verified。`src/frontend/src/components/composer.tsx:153` 旧快照误报已保存见 f0001。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:47` 可读回已持久化内容和附件引用，`src/frontend/src/components/composer.tsx:116` 恢复。
- AC-0011：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:20` 锁行验证版本，读写草稿无需发信权限。
- AC-0012：TICK-VALID，re_verified。`src/mail_core/blobs/gc.py:57` 统计草稿引用，`src/mail_core/api/outgoing.py:83` 按版本单独删除。
- AC-0013：TICK-VOID，re_verified。`src/frontend/src/components/composer.tsx:85` 撤销入口过期见 f0004。
- AC-0014：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:16` 限会话并复用 CSRF，109 行服务端调度，`src/mail_core/mail/application/outgoing.py:203` 再次预检。
- AC-0015：TICK-VALID，re_verified。`src/mail_core/accounts/submission.py:138` Graph 使用 MIME 提交，170 行 SMTP 使用独立信封和 send_message 去掉密送头。
- AC-0016：TICK-VOID，re_verified。`src/mail_core/api/outgoing.py:99` 直接重试失败，结果残留见 f0005、f0006。
- AC-0017：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:183` 启动转待核实且不重放，`src/frontend/src/components/composer.tsx:14` 提示查看已发送。
- AC-0018：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0253/gmail_delivery.log` 与 `.scratch/e2e_t0253/graph_consented_delivery.log` 两份自发自收回执，未重新投递。
- AC-0019：TICK-VOID，re_verified。`src/mail_core/mail/application/outgoing.py:218` 重试结果仍带旧拒收地址见 f0006。
- AC-0020：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:97` 按账号进入 sent 视图，未写远端副本。
- AC-0021：TICK-VOID，re_verified。`src/mail_core/api/outgoing.py:70` 编辑部分拒收邮件会失去原本地结果见 f0006。

coverage = 20 / 21

verdict: FAIL

## Round 2 (2026-12-30T12:10:53+08:00)

reviewed_scope: c591e2ce4e16c92f

### t0253_code_f0012 - 保存路径分支增加

- 严重度：minor
- 锚点：圈复杂度
- 位置：`src/mail_core/api/outgoing.py:53`、`src/frontend/src/components/composer.tsx:167`
- 问题：按分支、推导式和短路估算，后端 save 约 17，前端 write 超过 15。前者同时处理历史回执和草稿写入，后者同时负责分步上传、失败收集和快照确认。
- 建议：并入 t0270，单独抽出回执保存与单文件上传步骤。

### 结论

- t0253_code_f0001 已消除。`src/frontend/src/components/composer.tsx:200-205` 串行写入，仅当前快照更新保存提示。
- t0253_code_f0002 已消除。`src/frontend/src/components/composer.tsx:169-189` 按文件上传，按需只重试指定 ID。
- t0253_code_f0003 已消除。`src/frontend/src/lib/composer.ts:67-74` 按 ID 处理正文与附件列表。
- t0253_code_f0004 已消除。`src/frontend/src/components/composer.tsx:27-37` 按截止时间失效，点击再次检查。
- t0253_code_f0005 已消除。`src/frontend/src/components/composer.tsx:75-80` 打开失败结果先转为新修订草稿。
- t0253_code_f0006 已消除。`src/mail_core/api/outgoing.py:68-84` 原结果保留在只读回执，重试范围单独保存。
- t0253_code_f0007 已消除。`src/frontend/src/lib/composer.ts:52` 限制标签长度，`src/mail_core/mail/application/outgoing.py:66` 保留相邻感叹号。
- t0253_code_f0008 仍存在。`src/mail_core/api/outgoing.py:40` 列表全量读取，归入 t0270。
- t0253_code_f0009 仍存在。`src/frontend/src/api/generated/schema.ts:3501` 响应契约待完善，归入 t0270。
- t0253_code_f0010 仍存在。`src/mail_core/mail/application/outgoing.py:115`、154 行复杂度归入 t0270。
- t0253_code_f0011 仍存在。`src/frontend/src/components/composer.tsx:40`、135 行复杂度归入 t0270。
- 本轮新发现：1 条 minor。
- 未进表的提示：净增超阈值文件仍为 `src/frontend/src/components/Sidebar.tsx` 1192 行、`src/mail_core/db/baseline.py` 481 行、`src/mail_core/mail/storage/models.py` 642 行及 `tests/e2e/full_stack.spec.ts` 716 行，生成物排除。build_mail 和 deliver 估算约 11、10。复核安全、正确性、契约、性能、架构、健壮性和文档规格，无新增阻断。
- 总体判断：前轮 7 项阻断已消除。
- 系统性 follow-up：t0270。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:88` 最小化复用编辑实例，274 行按屏宽切换布局。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/lib/composer.ts:38` 校验三栏地址，`src/frontend/src/components/composer.tsx:286` 支持粘贴编辑。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:296` 使用纯文本，`src/frontend/src/lib/composer.ts:51` 校验 HTTP 链接。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:227` 可跳过提醒，提交后进入发件箱。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:176` 显示分步进度，268 行按光标插图，299 行按文件重试。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:164` 汇总文件字节数，`src/frontend/src/components/composer.tsx:232` 等待上传保存完成。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:153` 按当前账号计算用量，307 行展示超额。
- AC-0008：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:66` 正确处理链接，101 行嵌入 CID，167 行核验文件归属。
- AC-0009：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:196-205` 完整保存当前快照后才显示成功。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:49` 返回持久草稿，`src/frontend/src/components/composer.tsx:136` 恢复编辑。
- AC-0011：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:20-26` 锁行校验版本，草稿保存独立于发送资格。
- AC-0012：TICK-VALID，re_verified。`src/mail_core/blobs/gc.py:57` 统计草稿引用，`src/mail_core/api/outgoing.py:103` 删除单份记录。
- AC-0013：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:124` 冻结版本和期限，134 行核验撤销，`src/frontend/src/components/composer.tsx:31` 定时失效。
- AC-0014：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:16` 限网页会话并复用 CSRF，126 行安排后台任务，`src/mail_core/mail/application/outgoing.py:204` 重验。
- AC-0015：TICK-VALID，re_verified。`src/mail_core/accounts/submission.py:138` Graph 提交 MIME，170 行 SMTP 独立信封及密送头处理。
- AC-0016：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:77` 持久化拒收范围，`src/mail_core/mail/application/outgoing.py:179` 阻止超范围重试。
- AC-0017：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:184` 重启转待核实，`src/frontend/src/components/composer.tsx:14` 提示检查已发送。
- AC-0018：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0253/gmail_delivery.log` 和 `.scratch/e2e_t0253/graph_consented_delivery.log` 已有回执，未重新发送。
- AC-0019：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:101-104` 展示账号、时间和结果，`src/mail_core/mail/application/outgoing.py:219` 清除旧拒收名单。
- AC-0020：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:117` 只切换账号已发送视图。
- AC-0021：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:71-76` 单独保存本地结果，独立于远端副本。

coverage = 20 / 21

verdict: PASS

## Round 3 (2026-12-30T12:17:10+08:00)

reviewed_scope: 055ac76168dea761

### 结论

- 核对范围：`docs/tasks/t0253_basic_composer/progress.md:77` 四个证据路径之间三处顿号改为中文逗号。按现有交付内容在内存还原三处顿号后重算指纹为 `c591e2ce4e16c92f`，与第二轮一致。四份实测回执均存在，沿用第二轮独立复核证据，未重跑测试或发信。
- t0253_code_f0001 已消除。`src/frontend/src/components/composer.tsx:200-205` 串行写入，仅当前快照更新保存提示。
- t0253_code_f0002 已消除。`src/frontend/src/components/composer.tsx:169-189` 按文件上传，按需只重试指定 ID。
- t0253_code_f0003 已消除。`src/frontend/src/lib/composer.ts:67-74` 按 ID 处理正文与附件列表。
- t0253_code_f0004 已消除。`src/frontend/src/components/composer.tsx:27-37` 按截止时间失效，点击再次检查。
- t0253_code_f0005 已消除。`src/frontend/src/components/composer.tsx:75-80` 打开失败结果先转为新修订草稿。
- t0253_code_f0006 已消除。`src/mail_core/api/outgoing.py:68-84` 原结果保留在只读回执，重试范围单独保存。
- t0253_code_f0007 已消除。`src/frontend/src/lib/composer.ts:52` 限制标签长度，`src/mail_core/mail/application/outgoing.py:66` 保留相邻感叹号。
- t0253_code_f0008 仍存在。`src/mail_core/api/outgoing.py:40` 列表全量读取，归入 t0270。
- t0253_code_f0009 仍存在。`src/frontend/src/api/generated/schema.ts:3501` 响应契约待完善，归入 t0270。
- t0253_code_f0010 仍存在。`src/mail_core/mail/application/outgoing.py:115`、154 行复杂度归入 t0270。
- t0253_code_f0011 仍存在。`src/frontend/src/components/composer.tsx:40`、135 行复杂度归入 t0270。
- t0253_code_f0012 仍存在。`src/mail_core/api/outgoing.py:53` 与 `src/frontend/src/components/composer.tsx:167` 保存逻辑复杂度建议并入 t0270。
- 本轮新发现：0 条。
- 未进表的提示：文件规模和圈复杂度见第二轮，交付源码未变化。
- 总体判断：证据路径及验收语义未变，前轮 7 项阻断均已消除。
- 系统性 follow-up：t0270。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:88` 最小化复用编辑实例，274 行按屏宽切换布局。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/lib/composer.ts:38` 校验三栏地址，`src/frontend/src/components/composer.tsx:286` 支持粘贴编辑。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:296` 使用纯文本，`src/frontend/src/lib/composer.ts:51` 校验 HTTP 链接。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:227` 可跳过提醒，提交后进入发件箱。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:176` 显示分步进度，268 行按光标插图，299 行按文件重试。
- AC-0006：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:164` 汇总文件字节数，`src/frontend/src/components/composer.tsx:232` 等待上传保存完成。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:153` 按当前账号计算用量，307 行展示超额。
- AC-0008：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:66` 正确处理链接，101 行嵌入 CID，167 行核验文件归属。
- AC-0009：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:196-205` 完整保存当前快照后才显示成功。
- AC-0010：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:49` 返回持久草稿，`src/frontend/src/components/composer.tsx:136` 恢复编辑。
- AC-0011：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:20-26` 锁行校验版本，草稿保存独立于发送资格。
- AC-0012：TICK-VALID，re_verified。`src/mail_core/blobs/gc.py:57` 统计草稿引用，`src/mail_core/api/outgoing.py:103` 删除单份记录。
- AC-0013：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:124` 冻结版本和期限，134 行核验撤销，`src/frontend/src/components/composer.tsx:31` 定时失效。
- AC-0014：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:16` 限网页会话并复用 CSRF，126 行安排后台任务，`src/mail_core/mail/application/outgoing.py:204` 重验。
- AC-0015：TICK-VALID，re_verified。`src/mail_core/accounts/submission.py:138` Graph 提交 MIME，170 行 SMTP 独立信封及密送头处理。
- AC-0016：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:77` 持久化拒收范围，`src/mail_core/mail/application/outgoing.py:179` 阻止超范围重试。
- AC-0017：TICK-VALID，re_verified。`src/mail_core/mail/application/outgoing.py:184` 重启转待核实，`src/frontend/src/components/composer.tsx:14` 提示检查已发送。
- AC-0018：TICK-VALID，trust_prior。依赖 `.scratch/e2e_t0253/gmail_delivery.log` 和 `.scratch/e2e_t0253/graph_consented_delivery.log` 已有回执，未重新发送。
- AC-0019：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:101-104` 展示账号、时间和结果，`src/mail_core/mail/application/outgoing.py:219` 清除旧拒收名单。
- AC-0020：TICK-VALID，re_verified。`src/frontend/src/components/composer.tsx:117` 只切换账号已发送视图。
- AC-0021：TICK-VALID，re_verified。`src/mail_core/api/outgoing.py:71-76` 单独保存本地结果，独立于远端副本。

coverage = 20 / 21

verdict: PASS
