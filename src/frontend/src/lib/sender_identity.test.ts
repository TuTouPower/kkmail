import { expect, test } from 'vitest'
import { selectSender } from './sender_identity'

test('explicit sender survives navigation, unavailable choices never switch identity', () => {
  const a = { provider: 'imap', id: 'one', email: 'one@example.org', available: true, enabled: true, host: '', port: 465, username: '', starttls: false, is_default: true }
  const b = { ...a, id: 'two', email: 'two@example.org', is_default: false }
  expect(selectSender([a, b])).toBe(a)
  expect(selectSender([b])).toBeUndefined()
  expect(selectSender([a, b], b.id)).toBe(b)
  expect(selectSender([a, b], a.id, b.id)).toBe(b)
  expect(selectSender([a, { ...b, available: false }], a.id, b.id)).toBeUndefined()
})
