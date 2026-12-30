import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { __resetCsrfForTests } from './client'
import { flagOptimistic, flagOptimisticMany, findCachedMail, queryClient, queryKeys, setReadOptimistic, type MailItem } from './queries'

function rows(count: number): MailItem[] {
  return Array.from({ length: count }, (_, i) => ({
    id: 'm' + i, subject: 's' + i, from: 'a@x.test', is_read: false, is_flagged: false,
    has_attachments: false, accountEmail: 'a@x.test', accountId: 'acc',
    locations: [{ folder_id: 'f1', role: 'inbox' }],
  }))
}

function installFetch(failIds: Set<string>, endpoint: 'read' | 'flag', expectedValue: boolean, concurrency: { current: number; max: number }, order: string[]) {
  const field = endpoint === 'read' ? 'is_read' : 'is_flagged'
  vi.stubGlobal('fetch', async (input: string | URL, init?: RequestInit) => {
    const url = String(input)
    if (url === '/api/auth/me') return Response.json({ csrf_token: 'tok' })
    expect(url.endsWith('/' + endpoint)).toBe(true)
    expect(init?.method).toBe('POST')
    const body = JSON.parse(String(init?.body)) as Record<string, unknown>
    expect(body[field]).toBe(expectedValue)
    const id = url.split('/')[4]
    order.push(id)
    concurrency.current += 1
    concurrency.max = Math.max(concurrency.max, concurrency.current)
    await Promise.resolve()
    concurrency.current -= 1
    if (failIds.has(id)) return Response.json({ detail: 'rejected' }, { status: 409 })
    return Response.json({ id, success: true, [field]: expectedValue })
  })
}

function seed(items: MailItem[]) {
  queryClient.setQueryData(queryKeys.inbox(), { pages: [{ items, next_cursor: null }], pageParams: [null] })
}

describe('batch selection cache updates', () => {
  beforeEach(() => {
    queryClient.clear()
    __resetCsrfForTests()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('merges batch read cache updates, limits concurrency, preserves order and reports failures in order', async () => {
    const items = rows(120)
    const ids = items.map((m) => m.id)
    seed(items)
    const concurrency = { current: 0, max: 0 }
    const order: string[] = []
    installFetch(new Set(['m7', 'm115']), 'read', true, concurrency, order)
    const failed: MailItem[] = []
    await setReadOptimistic(items, true, true, failed)
    expect(order).toEqual(ids)
    expect(failed.map((m) => m.id)).toEqual(['m7', 'm115'])
    expect(concurrency.max).toBeLessThanOrEqual(50)
    expect(concurrency.max).toBeGreaterThan(1)
    expect(findCachedMail('m0')?.is_read).toBe(true)
    expect(findCachedMail('m7')?.is_read).toBe(false)
    expect(findCachedMail('m115')?.is_read).toBe(false)
  })

  it('merges batch flag cache updates with concurrency cap, order and per-item rollback', async () => {
    const items = rows(120)
    const ids = items.map((m) => m.id)
    seed(items)
    const concurrency = { current: 0, max: 0 }
    const order: string[] = []
    installFetch(new Set(['m3', 'm115']), 'flag', true, concurrency, order)
    const failed = await flagOptimisticMany(items, true, true)
    expect(order).toEqual(ids)
    expect(failed.map((m) => m.id)).toEqual(['m3', 'm115'])
    expect(concurrency.max).toBeLessThanOrEqual(50)
    expect(concurrency.max).toBeGreaterThan(1)
    expect(findCachedMail('m0')?.is_flagged).toBe(true)
    expect(findCachedMail('m3')?.is_flagged).toBe(false)
    expect(findCachedMail('m115')?.is_flagged).toBe(false)
  })
})

describe('batch intent ordering', () => {
  beforeEach(() => {
    queryClient.clear()
    __resetCsrfForTests()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('registers batch intents before a later single-message operation on the same message', async () => {
    const items = rows(60)
    seed(items)
    const order: string[] = []
    vi.stubGlobal('fetch', async (input: string | URL, init?: RequestInit) => {
      const url = String(input)
      if (url === '/api/auth/me') return Response.json({ csrf_token: 'tok' })
      const id = url.split('/')[4]
      const body = JSON.parse(String(init?.body)) as { is_flagged: boolean }
      order.push(`${id}:${body.is_flagged}`)
      await new Promise((resolve) => setTimeout(resolve, 1))
      return Response.json({ id, success: true })
    })
    const batch = flagOptimisticMany(items, true, true)
    const single = flagOptimistic(items[59], false, true)
    await Promise.all([batch, single])
    expect(order.filter((entry) => entry.startsWith('m59:'))).toEqual(['m59:true', 'm59:false'])
    expect(findCachedMail('m59')?.is_flagged).toBe(false)
  })
})

describe('read batch intent ordering', () => {
  beforeEach(() => {
    queryClient.clear()
    __resetCsrfForTests()
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('registers batch read intents before a later single read operation on the same message', async () => {
    const items = rows(60)
    seed(items)
    const order: string[] = []
    vi.stubGlobal('fetch', async (input: string | URL, init?: RequestInit) => {
      const url = String(input)
      if (url === '/api/auth/me') return Response.json({ csrf_token: 'tok' })
      const id = url.split('/')[4]
      const body = JSON.parse(String(init?.body)) as { is_read: boolean }
      order.push(`${id}:${body.is_read}`)
      await new Promise((resolve) => setTimeout(resolve, 1))
      return Response.json({ id, success: true })
    })
    const batch = setReadOptimistic(items, true, true, [])
    const single = setReadOptimistic([items[59]], false, true)
    await Promise.all([batch, single])
    expect(order.filter((entry) => entry.startsWith('m59:'))).toEqual(['m59:true', 'm59:false'])
    expect(findCachedMail('m59')?.is_read).toBe(false)
  })
})
