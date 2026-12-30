import { expect, test } from 'vitest'
import { newEditor, referencedFiles, removeImage, addresses, link, validateRecipients, warnings, limit } from './composer'

test('多收件人、跨栏去重和非法地址', () => {
  expect(addresses('"Last, First" <a@example.org>; 张三 <b@example.org>')).toHaveLength(2)
  expect(validateRecipients({ to: 'A <a@example.org>', cc: '', bcc: 'A@example.org' })).toContain('重复')
  expect(validateRecipients({ to: 'invalid', cc: '', bcc: '' })).toContain('无效')
  expect(validateRecipients({ to: '', cc: '', bcc: 'ok@example.org' })).toBe('')
})
test('链接、发送提醒与额度', () => {
  expect(link('查看', 'https://example.org')).toBe('[查看](https://example.org)')
  expect(() => link('查看', 'javascript:alert(1)')).toThrow()
  expect(warnings('', '见附件', 0)).toHaveLength(2)
  expect(limit('graph')).toBe(2097152)
  expect(limit('imap')).toBe(10485760)
})

test('image references follow changed labels, removal and manual edits', () => {
  const draft = newEditor().draft
  draft.files = [{ id: 'image', inline: true, size: 10, name: 'one' }]
  expect(referencedFiles(draft, 'text')).toEqual([])
  expect(referencedFiles(draft, '![new label](image)')).toEqual(draft.files)
  expect(removeImage('hi![new label](image)', 'image')).toEqual('hi')
  expect(() => link('x'.repeat(501), 'https://example.org')).toThrow()
})
