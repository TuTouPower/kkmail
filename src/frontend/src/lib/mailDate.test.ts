import { describe, expect, it } from 'vitest'
import { parseMailDate } from './mailDate'

describe('mail dates', () => {
  it('parses IMAP internaldate with offset', () => {
    expect(parseMailDate('20-Oct-2026 20:54:54 +0800')).toBe(Date.UTC(2026, 9, 20, 12, 54, 54))
  })
})
