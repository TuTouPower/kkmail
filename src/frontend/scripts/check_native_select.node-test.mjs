import assert from 'node:assert/strict'
import test from 'node:test'
import { findNativeControls, findNativeCssSelectors } from './check_native_select.mjs'

test('accepts token-driven primitive usage', () => {
  const problems = findNativeControls({
    'src/design-system/Select.tsx': 'return <div role="listbox"><Select value={value} /></div>',
    'src/components/form.tsx': '<label><Combobox id="tenant" value={value} /></label>',
  })
  assert.deepEqual(problems, [])
})

test('rejects native select and datalist with file and line', () => {
  const problems = findNativeControls({
    'src/components/legacy.tsx': 'const a = 1\n<select id="a" />\n<datalist id="b" />',
  })
  assert.deepEqual(problems, [
    { file: 'src/components/legacy.tsx', line: 2, tag: 'select' },
    { file: 'src/components/legacy.tsx', line: 3, tag: 'datalist' },
  ])
})

test('accepts .ds-select selectors and ignores non-element select text', () => {
  const problems = findNativeCssSelectors({
    'src/design-system/select.css': [
      '.ds-select { position: relative; }',
      '.ds-select-trigger, .ds-select-popover { color: var(--text); }',
      '#select-all[data-select-open="true"] { display: block; }',
    ].join('\n'),
  })
  assert.deepEqual(problems, [])
})

test('rejects native select and datalist CSS element selectors', () => {
  const problems = findNativeCssSelectors({
    'src/design-system/components.css': [
      '.settings-toolbar select { flex: 1; }',
      '.settings-account-row > select { grid-area: group; }',
      'select:focus, datalist { outline: none; }',
    ].join('\n'),
  })
  assert.deepEqual(problems, [
    { file: 'src/design-system/components.css', line: 1, tag: 'select' },
    { file: 'src/design-system/components.css', line: 2, tag: 'select' },
    { file: 'src/design-system/components.css', line: 3, tag: 'select' },
    { file: 'src/design-system/components.css', line: 3, tag: 'datalist' },
  ])
})
