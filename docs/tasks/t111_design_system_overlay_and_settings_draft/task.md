# Task spec

## 背景

t085 把设置页原生 select 迁移为 `Select` 原语，t104 又为阅读页图片菜单新增 `useMenu`；但两套弹层状态机仍并存：`Select`/`Combobox` 各自实现 open、outside pointer、Escape、焦点恢复，`useMenu` 只服务图片菜单。`Select` 弹层以 `position:absolute` 渲染在 `.settings-account-rows` 的滚动容器内，底部行打开时会被裁剪。CSS 仍保留 `.settings-account-row > select` 与 `.settings-toolbar select`，迁移后的 `.ds-select` 不匹配，窄屏 `@container (max-width:700px)` 下分组下拉丢失 `grid-area` 被自动塞进空网格单元；`700` 也不在 `breakpoints.ts` 单一来源中，而 `check_layout_contracts.mjs` 只扫描 `components.css` 的 `@media`，门禁无法发现。

设置页时区与翻译服务共用同一个 `draft`，任一保存成功执行 `setDraft({})` 会清掉另一表单未保存输入；浏览器翻译自测的 progress 回调在首次运行因 `translationCheck === null` 被全部丢弃，语言包下载期间只显示“测试中…”。

根因是设计系统缺少唯一弹层原语，断点“单一来源”只覆盖部分 CSS，设置草稿没有按 section 划分。按开发铁律，抽取统一 popover 原语并扩大门禁覆盖，不保留原生 select 遗留选择器。

## 契约区

### 范围

- 弹层原语：抽取单一 popover/menu 状态机（open、outside pointer、Escape、焦点恢复、定位/翻转），`Select`、`Combobox` 与阅读页图片菜单共同使用；删除重复实现。
- 定位：弹层 portal 到 body 或使用 fixed 定位，不被账号表滚动容器裁剪；键盘与焦点行为保持。
- 布局：删除 `.settings-account-row > select` / `.settings-toolbar select` 遗留规则，统一 `.ds-select`；容器断点进入 `breakpoints.ts`。
- 门禁：`check_layout_contracts.mjs` 扫描全部 design-system CSS，并把 `@container` 宽度纳入单一来源校验。
- 设置草稿：按 section 独立草稿（通用、翻译）；保存一处不清除另一处未保存输入。
- 翻译自测：首次点击即初始化进度占位状态，`downloadprogress` 可实时显示；测试结束/失败正确收敛。

### 非范围

- 翻译后端契约、分块、目标语言与源语言检测（t110）。
- 设置页信息架构与账户表单字段。
- 阅读器图片菜单的业务动作。

### 验收标准

<!-- 规范（门禁必留，不得删除） -->

只写可观察、可独立验证的行为；每条使用稳定且不复用的 `AC-NNN`。需真实部署或人工环境验证时在编号前加 `[deploy]`。创建时均为未勾选（`- [ ]`）；实施验证通过后由实施 Agent 就地打勾（`- [x]`）；由 Review Agent 独立复核打勾真实性。技术选型不作为行为 AC。review 判 FAIL 且需修改交付内容时，实施 Agent 撤回全部打勾，修复并重验后重新打勾；reviewer 用 `TICK-VALID` / `TICK-VOID` 逐条判定。

<!-- /规范 -->

- [ ] AC-001：设置账号表在 `@container (max-width:700px)` 下，分组 `Select` 位于 `group` 网格区域且不与状态/操作区重叠；工具栏筛选 `Select` 正常撑开；360px 视口无横向溢出。
- [ ] AC-002：账号表底部行打开分组下拉时，弹层完整可见，不被 `.settings-account-rows` 或 `.settings-account-table` 裁剪；页面滚动后位置仍正确。
- [ ] AC-003：`Select`、`Combobox` 与阅读页图片菜单共用同一弹层状态机；三者的 outside pointer、Escape、焦点恢复行为由同一实现驱动，不再各写一套。
- [ ] AC-004：在时区设置输入未保存值时切换到翻译服务输入并保存，时区草稿不丢失；反向保存时区也不清除翻译草稿。
- [ ] AC-005：首次点击“测试浏览器翻译”时，语言包下载进度即时显示，不再只有“测试中…”；测试完成/失败后进度状态收敛。
- [ ] AC-006：`npm run css:check` 在新增未登记 `@container` 断点或原生 select 选择器时失败；现有合法 CSS 通过。
- [ ] AC-007：前端单测、类型检查、构建与项目门禁全量通过。

### 可测试性声明

<!-- 规范（门禁必留，不得删除） -->

逐条说明不可自动测试的 AC 及替代验证；全部可测则写“全部 AC 可自动测试”。

<!-- /规范 -->

- 全部 AC 可自动测试。AC-001/AC-002 用组件测试与现有 360px 几何 E2E；AC-003 用行为测试覆盖三种调用方；AC-005 用 stub 进度事件。

## 上下文区

- 关联 spec：docs/specs/inbox_ui_and_search.md
- 来源：2026-11-30 十天累计改动审阅（`8b183109..d3d2df8a`）；已核对 `components.css:1938-1949`、`check_layout_contracts.mjs:19-38`、`SettingsModal.tsx:631,635-639,668`、`Select.tsx` 与 `useMenu.ts`。

### 有意不测

- 真实浏览器语言包下载耗时：用 `downloadprogress` stub 覆盖进度显示；真实下载由 t105 AC-009 承接。
- 原生操作系统弹层差异：已由 t085 禁止原生 select，不再覆盖。

### 测试策略

- 扩展 `Select.test.tsx`、`useMenu.test.tsx`、`SettingsModal.test.tsx` 与 360px 几何 E2E。
- 新增 CSS 门禁正反例：未登记 `@container`、原生 select 选择器、合法 `.ds-select`。
- 前端 lint/tsc/build。

### 未知契约清单

<!-- 规范（门禁必留，不得删除） -->

未核实的外部契约标为 `UNVERIFIED-BLOCKING` 或 `UNVERIFIED-SPIKE`；核实后改写为结论和验证方式。无则写“无”。

<!-- /规范 -->

- 无。弹层与断点契约在仓库内已完整可见。

### 风险与回退

- 风险：popover 改为 portal 后焦点顺序、滚动跟随与窄屏定位可能回归；草稿拆分触及设置保存逻辑；门禁扩大可能暴露历史 CSS。
- 回退：撤回实现 commit；恢复 select 与 useMenu 各自实现；门禁恢复只扫描 components.css。

### 依赖与约束

- 依赖 t085/t104 的 Select 与 useMenu 现状。
- 约束：不得引入运行时第三方弹层库；保持现有语义 token 与 36px 点击目标；键盘导航与 aria 属性不回归。

### Finalization 时更新的 blueprint

- `docs/blueprint/conventions.md`：设计系统弹层原语、容器断点单一来源与设置草稿规则。
- `docs/specs/inbox_ui_and_search.md`：设置交互与翻译自测进度契约。
- `docs/blueprint/testing.md`：CSS 门禁覆盖范围。
