# Task spec

## 背景

- 来源：t0291 review minor follow-up。
- 内容：
    - `src/frontend/src/components/local_outbox.test.tsx` 中本地发件箱无「隐藏验证码」控件的测试等待条件恒真，应先等待发件箱列表实际渲染结果再断言不含控件与文案。
    - `tests/e2e/full_stack.spec.ts` 验证码目录用例刷新后需继续断言列表重新遮码（开关处于选中状态、`.code-digits` 不显示），补回真实浏览器层 AC-0002 的刷新恢复遮码覆盖。
