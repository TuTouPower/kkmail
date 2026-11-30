import assert from 'node:assert/strict'
import test from 'node:test'
import {
  collectWidthValues,
  extractBreakpointValues,
  findBreakpointViolations,
  findToolbarContractProblems,
} from './check_layout_contracts.mjs'

const breakpoints = extractBreakpointValues('export const BREAKPOINTS = { mobile: 760, compact: 900, settingsAccountRow: 700 } as const')

test('extracts configured breakpoint values and the mobile breakpoint', () => {
  assert.deepEqual([...breakpoints.configured].sort((a, b) => a - b), [700, 760, 900])
  assert.equal(breakpoints.mobile, 760)
})

test('collects min/max and range widths from media and container preludes', () => {
  assert.deepEqual(collectWidthValues('(max-width: 700px)').sort(), [700])
  assert.deepEqual(collectWidthValues('(min-width: 760px) and (max-width: 900px)').sort(), [760, 900])
  assert.deepEqual(collectWidthValues('(400px <= width <= 900px)').sort(), [400, 900])
  assert.deepEqual(collectWidthValues('(width > 700px)').sort(), [700])
})

test('accepts registered media and container widths across design-system files', () => {
  const problems = findBreakpointViolations({
    'components.css': '@media (max-width: 760px) { .a { display: none; } }\n@container (max-width: 700px) { .b { display: none; } }',
    'select.css': '@media (max-width: 900px) { .c { display: none; } }',
  }, breakpoints.configured, breakpoints.mobile)
  assert.deepEqual(problems, [])
})

test('rejects an unregistered container width in another design-system CSS file', () => {
  const problems = findBreakpointViolations({
    'components.css': '@media (max-width: 760px) { .a { display: none; } }',
    'seldraft.css': '@container (max-width: 723px) { .b { display: none; } }',
  }, breakpoints.configured, breakpoints.mobile)
  assert.deepEqual(problems, ['seldraft.css: @container 宽度 723px 不在 breakpoints.ts 的单一来源中'])
})

test('rejects unregistered range endpoints and a missing mobile media query', () => {
  const problems = findBreakpointViolations({
    'components.css': '@container (361px <= width <= 760px) { .a { display: none; } }',
  }, breakpoints.configured, breakpoints.mobile)
  assert.deepEqual(problems, [
    'components.css: @container 宽度 361px 不在 breakpoints.ts 的单一来源中',
    'design-system CSS: 没有使用 mobile 断点 760px 的媒体查询',
  ])
})

test('rejects absolute toolbar actions and missing flex protection', () => {
  assert.deepEqual(
    findToolbarContractProblems('.app-toolbar-actions { position: absolute; }'),
    [
      'components.css: 工具栏操作区仍使用绝对定位覆盖主信息',
      'components.css: 工具栏操作区缺少 flex:0 0 auto 收缩保护',
    ],
  )
  assert.deepEqual(findToolbarContractProblems('.app-toolbar-actions { flex: 0 0 auto; }'), [])
})
