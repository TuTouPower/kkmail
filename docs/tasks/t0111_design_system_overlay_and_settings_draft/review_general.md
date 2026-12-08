# Task review t111（reviewer_focus: 通用）

- task：`t111_design_system_overlay_and_settings_draft`
- spec：`docs/tasks/t111_design_system_overlay_and_settings_draft/task.md`
- diff_anchor：`4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- target：`git diff 4846e00d7d77a0b09a0c6122b0fdaceb457760e8`
- round：2
- reviewed_at：2026-11-30T22:40:00+08:00

## Round 2 (2026-11-30T22:40:00+08:00)

reviewed_scope: ea02bb767e573fb0

### 前轮 finding 复核

- t0111_gen_f0001（important）：已消除。`src/frontend/src/design-system/Select.test.tsx:81` 新增 Combobox 用例，断言 listbox role、`aria-activedescendant`、ArrowDown 后 Enter 提交、Escape 关闭并恢复 input 焦点；与 `src/frontend/src/design-system/Select.tsx:98-158` 的独立 Combobox 键盘实现对应，非 mock 断言。独立运行 `npx vitest run src/design-system/Select.test.tsx` 为 5 passed。
- t0111_gen_f0002（minor）：已消除。`src/frontend/src/design-system/Select.tsx:147-154` 在输入无匹配时 `popover.hide(false)`，有匹配才 `show()`；`Select.test.tsx:109` 断言 `zzz` 后 `aria-expanded=false` 且无弹层、`goo` 后重新出现弹层。独立运行该文件 5 passed，无空 listbox 回归。
- t0111_gen_f0003（minor）：已消除。`docs/blueprint/conventions.md:142` 与 `docs/tasks/t111_design_system_overlay_and_settings_draft/progress.md:40` 均改为 `src/frontend/src/design-system/usePopover.ts`；交付文档正文无过期 `.tsx` 引用（仅 progress 处置理由保留旧名描述）。
- 修复面核对：相对 diff_anchor 的其余文件与 Round 1 审阅内容一致（stat 未变），新增改动集中在 `Select.tsx` / `Select.test.tsx` / `usePopover.ts` 尾空行与上述两处文档，未发现顺手改动或范围外变更。

### Findings

本轮新发现：0 条。

### 结论

- 前轮 finding 复核：3/3 已消除，均有代码/测试证据与独立命令结果，不依赖 progress 处置表自述。
- 本轮新发现：0 条
- 未进表的提示：`settings_workspace.spec.ts` 的 360px 用例仍只覆盖翻转/命中/选项点击，滚动跟随与外部点击由宽屏用例覆盖同一份 `usePopover` 代码路径，未出 finding；`git diff --check` 已无尾空行；无文件规模/复杂度异常。
- 总体判断：前轮唯一阻断项已补齐，全部 AC 打勾有实现与测试支撑，门禁全绿，本轮通过。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`breakpoints.ts` 登记 `settingsAccountRow: 700`，`components.css` 使用 `.ds-select` 网格/工具栏规则；`tests/e2e/settings_workspace.spec.ts:77` 的 360px 用例断言 grid-area=group、不与状态/操作区重叠、工具栏 max-width=none，E2E 31 passed。
- AC-0002：TICK-VALID，re_verified。`settings_workspace.spec.ts:147` 验证宽屏滚动容器底行翻转、滚动跟随、`elementFromPoint` 真实命中、外部点击与 Escape；`:180` 验证 360px 翻转/命中/点击；本轮 E2E 重跑通过。
- AC-0003：TICK-VALID，re_verified。Select/Combobox/图片菜单均复用 `usePopover`；`Select.test.tsx:23,81` 分别覆盖 Select 与 Combobox 的 listbox、`aria-activedescendant`、键盘选择，`MessageReader.test.tsx` 覆盖图片菜单焦点进入/恢复，`usePopover.test.tsx` 与 settings E2E 覆盖嵌套 dialog 首次 Escape；定向测试 5 passed。
- AC-0004：TICK-VALID，re_verified。`SettingsModal.test.tsx:216` 断言翻译保存 PUT 仅含翻译字段、时区草稿跨 `invalidateQueries` 保留并可继续保存；`:255` 断言保存失败时两份草稿均保留；前端全量 669 tests 通过。
- AC-0005：TICK-VALID，re_verified。`SettingsModal.test.tsx:298` 断言首次点击立即出现检查占位、progress 显示 40%、完成后进入终态、迟到 90% progress 被忽略；实现由 generation + terminal ref 守护。
- AC-0006：TICK-VALID，re_verified。`npm test` 内 `css:check` 通过；`check_layout_contracts.node-test.mjs` 覆盖另一 CSS 文件的未登记 `@container`/range 端点，`check_native_select.node-test.mjs` 覆盖 CSS 原生元素选择器与 TSX 原生控件，合法 `.ds-select` 通过。
- AC-0007：TICK-VALID，re_verified。本轮实测 `src/frontend npm test`（60 files/669 tests，含 openapi:check 与 css:check）、`npx tsc -b`、`npm run lint`、`npm run build`、`npm run test:e2e`（31 passed）、`pytest .repo_template/tests -q -m contract`（389 passed/1 skipped）、`src/desktop npm test` 与 `check_doc_sensitive.py docs --check` 全部通过。

coverage = 7 / 7

verdict: PASS
