import { vi, afterEach, test, expect } from 'vitest'
import { cleanup, render, click, waitFor } from '../../test/render'
import { StorageOverview } from './storage_overview'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })
test('unknown disk, empty account, and failed refresh never show fabricated amounts', async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({
    disk:null, accounts:[{email:'empty@example.org',total:0,attachments:0},{email:'a@example.org',total:800,attachments:200}],
    logical:1000, unique:400, saved:600, drafts:100, outbox:100,
  })).mockResolvedValueOnce(Response.json({}, {status:503}))
  vi.stubGlobal('fetch',fetch)
  const { container } = await render(<StorageOverview />)
  await waitFor(() => expect(container.textContent).toContain('empty@example.org'))
  expect(container.textContent).toContain('磁盘用量未知')
  expect(container.textContent).toContain('25%')
  expect(container.textContent).not.toMatch(/NaN|Infinity|0%/)
  await click(container.querySelector('button'))
  await waitFor(() => expect(container.textContent).toContain('存储统计未知'))
  expect(container.textContent).not.toContain('600 B')
  expect(fetch).toHaveBeenCalledTimes(2)
  for (const [,init] of fetch.mock.calls) expect(init.method ?? 'GET').toBe('GET')
})
