# Task review t0291（reviewer_focus: 通用）

- task：`t0291_verification_ui_controls`
- spec：`docs/tasks/t0291_verification_ui_controls/task.md`
- diff_anchor：`fd7bc3c70b19c8413b806bd01b0276e10fb361a6`
- target：`git diff fd7bc3c70b19c8413b806bd01b0276e10fb361a6`
- round：1
- reviewed_at：2027-01-02T12:09:39+08:00

reviewed_scope: 18a4d729407654dd

## Findings

### t0291_gen_f0001 - 本地发件箱无控件测试的等待条件恒真

- 严重度：minor
- 锚点：测试可信度；等待条件未实际等待任何可观察状态
- 位置：`src/frontend/src/components/local_outbox.test.tsx:27`
- 问题：`waitFor(() => expect(button('本地发件箱') || container.querySelector('.list-pane')).toBeTruthy())` 中 `.list-pane` 在首次渲染即同步存在，且 `OutboxList` 头部没有文案为「本地发件箱」的按钮，等待条件恒为真；测试未等待发件箱数据加载完成就执行无控件断言。当前实现静态不在该组件渲染控件，断言本身仍成立，但若后续按数据加载结果条件渲染控件，该测试会漏检。
- 建议：改为等待实际渲染结果（如列表标题或行元素），再断言页面不含「隐藏验证码」与 `.code-hidden-toggle`。

### t0291_gen_f0002 - 全栈用例刷新后不再校验遮码恢复

- 严重度：minor
- 锚点：AC-0002 刷新后保持既有遮码行为；端到端覆盖较基线弱化
- 位置：`tests/e2e/full_stack.spec.ts:949`
- 问题：原用例在 `page.reload()` 后用详情内验证码按钮文本为「复制码」验证刷新恢复遮码；详情按钮移除后新用例仅断言正文可见与详情无复制按钮，返回验证码目录后也只断言开关可见，未断言刷新后列表重新遮码（开关 `checked` 或 `.code-digits` 数量为 0）。`src/frontend/src/components/verification_codes.test.tsx` 仍覆盖 store 合并逻辑，行为实现未被改动，但 AC-0002 的刷新恢复在真实浏览器层失去直接断言。
- 建议：在 `page.reload()` 后重新进入验证码目录时补充开关处于选中状态及列表 `.code-digits` 数量为 0 的断言。

## 结论

- 本轮新发现：2 条
- 未进表的提示：无
- 总体判断：实现最小且符合范围与不变量，控件仅在验证码目录标题操作行写信左侧渲染，详情仅移除重复 `CodeButtons`，列表 `CodeButtons` 与显隐/复制语义保留；仅余 2 条非阻断测试质量 minor，PASS。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/components/verification_codes.tsx:111-115` 将带 `code-hidden-toggle` 类的 label 放入 `.list-primary-actions` 且紧随 `ComposeButton` 之前；`src/frontend/src/components/code_folder.test.tsx:164-184`、`MessageList.test.tsx:124-129`、`local_outbox.test.tsx:24-30` 覆盖顺序/非验证码界面隐藏；`tests/e2e/sidebar_tree.spec.ts:889-917` 在 360px 宽核对包围盒无重叠与无横向溢出，`.scratch/e2e_t0291/full_stack.log:27` 记录全栈新用例通过。
- AC-0002：TICK-VALID，re_verified。`verification_codes.tsx:112` 复用 `hideCodes` 并即时写回 store，`code_folder.test.tsx:167-183` 与既有揭示/复制用例、`verification_codes.test.tsx` 刷新恢复遮码用例覆盖显隐切换与复制保留；`tests/e2e/full_stack.spec.ts:919-936` 真实浏览器验证遮码切换、复制剪贴板与打开原信不写剪贴板，仅刷新后列表遮码断言较弱（见 f0002）。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/components/MessageReader.tsx` 删除 `CodeButtons` 导入及渲染，详情只保留 `maskCodes` 主题遮码；`MessageList.tsx:536` 保留列表快捷复制；`MessageReader.test.tsx:536-551`、`sidebar_tree.spec.ts:926-929` 与 `full_stack.spec.ts:946-952` 断言正文原始内容展示且详情无复制验证码按钮，全栈日志 `full_stack.log:27` 通过。

coverage = 3 / 3

verdict: PASS
