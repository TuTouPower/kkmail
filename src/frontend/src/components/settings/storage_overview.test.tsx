import { vi, afterEach, test, expect } from 'vitest'
import { cleanup, render, click, waitFor } from '../../test/render'
import { StorageOverview } from './storage_overview'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

function usage(overrides: Record<string, unknown> = {}) {
  return {
    accounts: [
      { email: 'empty@example.org', total: 0, attachments: 0 },
      { email: 'a@example.org', total: 1600, attachments: 400 },
    ],
    logical: 2560,
    unique: 1536,
    saved: 1024,
    drafts: 512,
    outbox: 256,
    ...overrides,
  }
}

function buttonByText(container: HTMLElement, text: string): HTMLButtonElement {
  const button = [...container.querySelectorAll('button')].find(node => node.textContent?.includes(text))
  if (!button) throw new Error(`button not found: ${text}`)
  return button
}

function expectNoDiskStatistics(container: HTMLElement) {
  expect(container.querySelector('progress')).toBeNull()
  expect(container.textContent ?? '').not.toMatch(/磁盘|数据所在|整盘/)
  expect(container.textContent ?? '').not.toMatch(/NaN|Infinity/)
}

test('shows deduplicated kkmail usage first with breakdown and account ratios, never disk statistics', async () => {
  let resolveResponse!: (response: Response) => void
  const fetch = vi.fn().mockImplementationOnce(() => new Promise<Response>(resolve => { resolveResponse = resolve }))
  vi.stubGlobal('fetch', fetch)
  const { container } = await render(<StorageOverview />)

  expect(container.querySelector('[role="status"]')?.textContent).toContain('正在读取存储用量')
  expectNoDiskStatistics(container)

  resolveResponse(Response.json(usage()))
  await waitFor(() => expect(container.textContent).toContain('a@example.org'))

  const cards = container.querySelectorAll('.settings-card')
  expect(cards).toHaveLength(2)
  const usageCard = cards[0]
  expect(usageCard.querySelector('h2')?.textContent).toBe('kkmail 文件用量')
  expect(usageCard.querySelector('div')?.textContent).toBe('去重后用量1.5 KB')
  expect(usageCard.textContent).toContain('按引用合计2.5 KB')
  expect(usageCard.textContent).toContain('去重节省1 KB')
  expect(usageCard.textContent).toContain('其中 · 草稿附件512 B')
  expect(usageCard.textContent).toContain('其中 · 本地发件箱附件256 B')
  expect(usageCard.textContent).toContain('包含在用加密原信及单独提取的附件')
  expect(usageCard.textContent).toContain('不含数据库、日志和待清理文件')

  const accountRows = [...cards[1].querySelectorAll(':scope > div')]
  const emptyRow = accountRows.find(row => row.textContent?.includes('empty@example.org'))
  const usedRow = accountRows.find(row => row.textContent?.includes('a@example.org'))
  expect(emptyRow?.textContent).toContain('0 B')
  expect(emptyRow?.textContent).toContain('附件占比 —')
  expect(emptyRow?.textContent).not.toContain('0%')
  expect(usedRow?.textContent).toContain('1.6 KB')
  expect(usedRow?.textContent).toContain('附件占比 25%')
  expectNoDiskStatistics(container)
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(fetch.mock.calls[0][0]).toContain('/api/settings/storage')
  expect(fetch.mock.calls[0][1].method ?? 'GET').toBe('GET')
})

test('shows empty state when no accounts exist and no disk statistics', async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json(
    usage({ accounts: [], logical: 0, unique: 0, saved: 0, drafts: 0, outbox: 0 }),
  ))
  vi.stubGlobal('fetch', fetch)
  const { container } = await render(<StorageOverview />)
  await waitFor(() => expect(container.textContent).toContain('暂无账号'))
  expect(container.textContent).toContain('去重后用量0 B')
  expectNoDiskStatistics(container)
  expect(container.textContent).not.toContain('磁盘用量未知')
})

test('initial failure is explicit and retry shows latest statistics', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ detail: 'backend unavailable' }, { status: 503 }))
    .mockResolvedValueOnce(Response.json(usage({
      accounts: [{ email: 'latest@example.org', total: 2000, attachments: 1000 }],
      logical: 3072,
      unique: 2048,
      saved: 1024,
      drafts: 0,
      outbox: 0,
    })))
  vi.stubGlobal('fetch', fetch)
  const { container } = await render(<StorageOverview />)
  await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toContain('存储统计未知'))
  expect(container.textContent).not.toContain('0 B')
  expectNoDiskStatistics(container)
  expect(buttonByText(container, '刷新用量').disabled).toBe(false)
  await click(buttonByText(container, '刷新用量'))
  await waitFor(() => expect(container.textContent).toContain('latest@example.org'))
  expect(container.querySelector('[role="alert"]')).toBeNull()
  expect(container.textContent).toContain('去重后用量2 KB')
  expect(container.textContent).toContain('附件占比 50%')
  expect(fetch).toHaveBeenCalledTimes(2)
  for (const [, init] of fetch.mock.calls) expect(init.method ?? 'GET').toBe('GET')
})

test('failed refresh hides previous totals and retry shows the new snapshot', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(usage()))
    .mockResolvedValueOnce(Response.json({ detail: 'backend unavailable' }, { status: 503 }))
    .mockResolvedValueOnce(Response.json(usage({
      accounts: [{ email: 'new@example.org', total: 2400, attachments: 1200 }],
      logical: 4096,
      unique: 3072,
      saved: 1024,
      drafts: 0,
      outbox: 0,
    })))
  vi.stubGlobal('fetch', fetch)
  const { container } = await render(<StorageOverview />)
  await waitFor(() => expect(container.textContent).toContain('a@example.org'))
  await click(buttonByText(container, '刷新用量'))
  await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toContain('存储统计未知'))
  expect(container.textContent).not.toContain('a@example.org')
  expect(container.textContent).not.toContain('去重后用量')
  expect(container.textContent).not.toContain('1.5 KB')
  expectNoDiskStatistics(container)
  expect(buttonByText(container, '刷新用量').disabled).toBe(false)
  await click(buttonByText(container, '刷新用量'))
  await waitFor(() => expect(container.textContent).toContain('new@example.org'))
  expect(container.querySelector('[role="alert"]')).toBeNull()
  expect(container.textContent).toContain('去重后用量3 KB')
  expect(container.textContent).toContain('附件占比 50%')
  expect(fetch).toHaveBeenCalledTimes(3)
  for (const [, init] of fetch.mock.calls) expect(init.method ?? 'GET').toBe('GET')
})
