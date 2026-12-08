# Task spec

## 背景

t085 把设置页原生 select 迁移为 `Select` 原语，t104 又为阅读页图片菜单新增 `useMenu`；但两套弹层状态机仍并存：`Select`/`Combobox` 各自实现 open、outside pointer、Escape、焦点恢复，`useMenu` 只服务图片菜单。`Select` 弹层以 `position:absolute` 渲染在 `.settings-account-rows` 的滚动容器内，底部行打开时会被裁剪。CSS 仍保留 `.settings-account-row > select` 与 `.settings-toolbar select`，迁移后的 `.ds-select` 不匹配，窄屏 `@container (max-width:700px)` 下分组下拉丢失 `grid-area` 被自动塞进空网格单元；`700` 也不在 `breakpoints.ts` 单一来源中，而 `check_layout_contracts.mjs` 只扫描 `components.css` 的 `@media`，门禁无法发现。现有设置 E2E 的窄屏矩阵没有 360px，也未打开底行弹层验证实际可点击。

设置页时区与翻译服务共用同一个 `draft`，任一保存成功执行 `setDraft({})` 会清掉另一表单未保存输入，现有验收只断言草稿仍显示，无法证明另一 section 的草稿没有被错误提交；浏览器翻译自测的 progress 回调在首次运行因 `translationCheck === null` 被全部丢弃，语言包下载期间只显示“测试中…”，迟到 progress 也可能覆盖终态。

根因是设计系统缺少唯一弹层原语，断点“单一来源”只覆盖部分 CSS，设置草稿没有按 section 划分。按开发铁律，抽取统一 popover 原语并扩大门禁覆盖，不保留原生 select 遗留选择器。

## 契约区

### 范围

- 弹层原语：抽取单一 popover/menu 状态机（open、outside pointer、Escape、焦点恢复、定位/翻转），`Select`、`Combobox` 与阅读页图片菜单共同使用；删除重复实现。复用属结构性约束，行为 AC 分别验证各调用方。
- 定位与交互：弹层 portal 到 body 或使用 fixed 定位，不被账号表滚动容器裁剪；宽屏滚动容器与 360px 两种场景覆盖底行翻转、滚动跟随、选项点击、外部点击、弹层关闭；嵌套对话框第一次 Escape 只关弹层。
- 布局：删除 `.settings-account-row > select` / `.settings-toolbar select` 遗留规则，统一 `.ds-select`；容器断点进入 `breakpoints.ts`。
- 门禁：`check_layout_contracts.mjs` 扫描全部 design-system CSS，并覆盖 `@media` 与 `@container` 的 min/max/range 宽度；原生控件扫描区分 CSS 选择器与 TSX 控件源码。
- 设置草稿：按 section 独立草稿（通用、翻译）；保存一处只提交本 section 字段，不清除另一处未保存输入；另一草稿不提前持久化，刷新查询后仍可继续保存；保存失败保留当前草稿。
- 翻译自测：首次点击即初始化进度占位状态，`downloadprogress` 可实时显示；测试完成/失败进入终态，迟到 progress 不覆盖终态。

### 非范围

- 翻译后端契约、分块、目标语言与源语言检测（t110）。
- 设置页信息架构与账户表单字段。
- 阅读器图片菜单的业务动作。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNNN`（0001~9999，0000 为模板占位符）。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [x] AC-0001：设置账号表在 `@container (max-width:700px)` 与 360px 视口下，分组 `Select` 位于 `group` 网格区域且不与状态/操作区重叠；工具栏筛选 `Select` 正常撑开；无横向溢出。
- [x] AC-0002：账号表底部行打开分组下拉时，弹层完整可见、可点击，不被 `.settings-account-rows` 或 `.settings-account-table` 裁剪；宽屏滚动容器与 360px 场景均覆盖底行翻转、滚动跟随、选项点击、外部点击与关闭。
- [x] AC-0003：`Select`、`Combobox` 与阅读页图片菜单共用同一弹层状态机（结构性约束）；行为 AC 分别验证 Select/Combobox 的 listbox、`aria-activedescendant` 与键盘选择，图片菜单的焦点进入/恢复，以及嵌套对话框第一次 Escape 只关弹层。
- [x] AC-0004：在时区设置输入未保存值时切换到翻译服务输入并保存，`PUT /api/settings` 只包含翻译字段，时区草稿仍在且未被提前持久化；重新读取服务端值后时区草稿可继续保存。反向保存时区同样不清除翻译草稿；保存失败保留当前草稿。
- [x] AC-0005：首次点击“测试浏览器翻译”时，语言包下载进度即时显示，不再只有“测试中…”；测试完成/失败后进入终态，迟到的 progress 事件不覆盖终态。
- [x] AC-0006：`npm run css:check` 在任一 design-system CSS 新增未登记 `@media`/`@container` 宽度、遗留原生 select CSS 选择器或应用源码新增原生 `<select>`/`<datalist>` 时失败；合法 `.ds-select` 与已登记断点通过。反例至少含另一 CSS 文件的未登记容器宽度、CSS 原生选择器与 TSX 原生控件。
- [x] AC-0007：前端单测、类型检查、构建与项目门禁全量通过；门禁命令与取证口径按 `docs/blueprint/testing.md` 与本 task 测试策略执行。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-0001/AC-0002 用组件测试与宽屏/360px 几何 E2E（含底行弹层命中测试）；AC-0003 用三种调用方行为测试；AC-0005 用 stub 进度事件；AC-0006 用门禁正反例。

## 上下文区

- 关联 spec：docs/specs/inbox_ui_and_search.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已核对 `components.css:1938-1949`、`check_layout_contracts.mjs:19-38`、`SettingsModal.tsx:631,635-639,668`、`Select.tsx` 与 `useMenu.ts`。Codex 审阅 111-01..111-03 已纳入本规格（见 progress.md）。

### 有意不测

- 真实浏览器语言包下载耗时：用 `downloadprogress` stub 覆盖进度显示；真实下载由 t105 AC-0009 承接。
- 原生操作系统弹层差异：已由 t085 禁止原生 select，不再覆盖。

### 测试策略

- 门禁口径：前端单测/类型/构建用 `docs/blueprint/testing.md` 的 `test_cmd`；黑盒 E2E 用 `blackbox_verify`；后端 PG 不在本 task 范围。未执行项必须在 `progress.md` 记录命令、跳过原因与替代证据。
- 扩展 `Select.test.tsx`、`useMenu.test.tsx`、`SettingsModal.test.tsx` 与 `settings_workspace.spec.ts`：宽屏滚动容器、360px、底行弹层翻转/点击/滚动跟随、外部点击、Escape、焦点恢复、嵌套对话框。
- 草稿测试断言 `PUT /api/settings` 字段集合与服务端未提前持久化；失败保留。
- CSS 门禁正反例：另一 CSS 文件的未登记 `@container`、CSS 原生选择器、TSX 原生控件；合法 `.ds-select`。
- 前端 lint/tsc/build。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。弹层、断点与原生控件契约在仓库内已完整可见。

### 风险与回退

- 风险：popover 改为 portal 后焦点顺序、滚动跟随与窄屏定位可能回归；草稿拆分触及设置保存逻辑；门禁扩大可能暴露历史 CSS。
- 回退：撤回实现 commit；恢复 select 与 useMenu 各自实现；门禁恢复只扫描 components.css。

### 依赖与约束

- 依赖 t085/t104 的 Select 与 useMenu 现状；与 t110 冲突（同一前端翻译/设置文件边界）。
- 依赖 t110 作为共享 full PG/门禁基线（翻译 API 测试签名修复）；本 task 无后端 PG 变更，但 t110 合入后再执行全仓门禁。
- 约束：不得引入运行时第三方弹层库；保持现有语义 token 与 36px 点击目标；键盘导航与 aria 属性不回归；弹层必须可被真实命中测试点击。

### Finalization 时更新的 blueprint

- `docs/blueprint/conventions.md`：设计系统弹层原语、容器断点单一来源、设置草稿字段隔离规则。
- `docs/specs/inbox_ui_and_search.md`：设置交互与翻译自测进度契约。
- `docs/blueprint/testing.md`：CSS 门禁覆盖范围与 E2E 场景。
