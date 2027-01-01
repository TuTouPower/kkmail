// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, click, render, waitFor } from '../test/render'
import { __resetCsrfForTests } from '../api/client'
import { findCachedMail, queryClient, queryKeys, type MailItem } from '../api/queries'
import { useSelection } from './use_selection'

function rows(count: number): MailItem[] {
  return Array.from({ length: count }, (_, i) => ({
    id: 'm' + i, subject: 's' + i, from: 'a@x.test', is_read: false, is_flagged: false,
    has_attachments: false, accountEmail: 'a@x.test', accountId: 'acc',
    locations: [{ folder_id: 'f1', role: 'inbox' }],
  }))
}

function Harness({ items, ids }: { items: MailItem[]; ids: string[] }) {
  const { updating, failures, applySelection, retryFailure } = useSelection(items, ids, 'scope')
  return <div>
    <button onClick={() => void applySelection('设为已读')}>run</button>
    <button onClick={() => void applySelection('删除')}>delete</button>
    <button onClick={() => failures[0] && retryFailure(failures[0])}>retry</button>
    <span data-updating={String(updating)}>{failures.map((m) => m.id).join(',')}</span>
  </div>
}

function seed(items: MailItem[]) {
  queryClient.setQueryData(queryKeys.inbox(), { pages: [{ items, next_cursor: null }], pageParams: [null] })
}

function stubFetch(failOnce: Set<string>, order: string[], concurrency?: { current: number; max: number }) {
  vi.stubGlobal('fetch', async (input: string | URL, init?: RequestInit) => {
    const url = String(input)
    if (url === '/api/auth/me') return Response.json({ csrf_token: 'tok' })
    const [_prefix, _api, _mail, _messages, id, action] = url.split('/')
    order.push(`${id}:${action}`)
    if (concurrency) {
      concurrency.current += 1
      concurrency.max = Math.max(concurrency.max, concurrency.current)
    }
    expect(init?.method).toBe('POST')
    await Promise.resolve()
    if (concurrency) concurrency.current -= 1
    if (failOnce.delete(id)) return Response.json({ detail: 'rejected' }, { status: 409 })
    return Response.json({ id, success: true })
  })
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  queryClient.clear()
})

describe('useSelection bulk actions', () => {
  it('applies selected read state in batches in original order and keeps per-message failures', async () => {
    const items = rows(120)
    const ids = items.map((m) => m.id)
    seed(items)
    __resetCsrfForTests()
    const failOnce = new Set(['m2', 'm115'])
    const posted: string[] = []
    stubFetch(failOnce, posted)
    const { container } = await render(<Harness items={items} ids={ids} />)
    await click([...container.querySelectorAll('button')].find((b) => b.textContent === 'run')!)
    await waitFor(() => expect(container.querySelector('span')?.textContent).toBe('m2,m115'))
    expect(posted).toEqual(ids.map((id) => `${id}:read`))
    await click([...container.querySelectorAll('button')].find((b) => b.textContent === 'retry')!)
    await waitFor(() => expect(container.querySelector('span')?.textContent).toBe('m115'))
  })

  it('deletes selected messages in batches, removes only successful ones and retries failures', async () => {
    const items = rows(60)
    const ids = items.map((m) => m.id)
    seed(items)
    __resetCsrfForTests()
    vi.stubGlobal('confirm', () => true)
    const failOnce = new Set(['m2', 'm55'])
    const posted: string[] = []
    const concurrency = { current: 0, max: 0 }
    stubFetch(failOnce, posted, concurrency)
    const { container } = await render(<Harness items={items} ids={ids} />)
    await click([...container.querySelectorAll('button')].find((b) => b.textContent === 'delete')!)
    await waitFor(() => expect(container.querySelector('span')?.textContent).toBe('m2,m55'))
    expect(posted).toEqual(ids.map((id) => `${id}:trash`))
    expect(concurrency.max).toBeLessThanOrEqual(50)
    expect(concurrency.max).toBeGreaterThan(1)
    expect(findCachedMail('m0')).toBeUndefined()
    expect(findCachedMail('m2')).toBeDefined()
    expect(findCachedMail('m55')).toBeDefined()
    await click([...container.querySelectorAll('button')].find((b) => b.textContent === 'retry')!)
    await waitFor(() => expect(container.querySelector('span')?.textContent).toBe('m55'))
    expect(findCachedMail('m2')).toBeUndefined()
    expect(findCachedMail('m55')).toBeDefined()
  })
})

it.each(['m0', 'm1'])('batch delete closes only a successfully removed reader (%s)', async id => {
  const { useMailStore } = await import('../store/mailStore')
  const items = rows(2)
  seed(items)
  __resetCsrfForTests()
  vi.stubGlobal('confirm', () => true)
  stubFetch(new Set(['m1']), [])
  useMailStore.getState().setSelectedKey(id)
  try {
    const { container } = await render(<Harness items={items} ids={['m0','m1']} />)
    await click(container.querySelectorAll('button')[1])
    await waitFor(() => expect(container.querySelector('span')?.textContent).toBe('m1'))
    expect(useMailStore.getState().selectedKey).toBe(id === 'm0' ? null : id)
  } finally {
    useMailStore.getState().setSelectedKey(null)
  }
})
