import { act } from 'react'
import { afterEach, test, vi, expect } from 'vitest'
import { cleanup, click, render, waitFor, typeInto, changeSelect } from '../test/render'
import { queryClient } from '../api/queries'
import { useMailStore } from '../store/mailStore'
import Composer from './composer'

const senders = [
  { id: 'a', email: 'a@example.org', is_default: true, provider: 'imap', available: true },
  { id: 'b', email: 'b@example.org', provider: 'graph', available: true },
]

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  useMailStore.setState({ composePanel: null, senderId: undefined })
})

async function open() {
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify(senders), { headers: { 'Content-Type': 'application/json' } }))
  queryClient.setQueryData(['senders'], senders)
  useMailStore.setState({ composePanel: 'edit', view: { type: 'allInbox' } })
  const { container } = await render(<Composer />)
  const button = (label: string) => [...container.querySelectorAll('button')].find(b => b.textContent === label) ?? null
  return { container, button }
}

test('draft preserves sender through navigation, rejects duplicate recipients before sending', async () => {
  const { container, button } = await open()
  const picker = () => container.querySelector('[aria-label="发件账号"]')
  await changeSelect(picker(), 'b')
  await click(button('最小化'))
  act(() => useMailStore.getState().setView({ type: 'account', accountId: 'a', email: 'a@example.org' }))
  await click(container.querySelector('.compose-mini'))
  expect(picker()?.textContent).toContain('b@example.org')
  await click(button('抄送 / 密送'))
  const [to,, bcc] = container.querySelectorAll<HTMLInputElement>('fieldset input')
  for (const field of [to, bcc]) {
    const event = new Event('paste', { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'clipboardData', { value: { getData: () => 'Name <one@example.org>' } })
    act(() => { field.dispatchEvent(event) })
  }
  await click(button('发送'))
  expect(container.textContent).toContain('重复')
})

test('switching sender rechecks total bytes and keeps the file available for removal', async () => {
  const { container, button } = await open()
  const input = container.querySelector<HTMLInputElement>('[aria-label="添加附件"]')!
  const file = new File([new Uint8Array(2097153)], 'large.pdf')
  Object.defineProperty(input, 'files', { value: [file] })
  act(() => { input.dispatchEvent(new Event('change', { bubbles: true })) })
  await waitFor(() => expect(container.textContent).toContain('large.pdf'), 3000)
  await changeSelect(container.querySelector('[aria-label="发件账号"]'), 'b')
  expect(container.textContent).toContain('超限 1 字节')
  expect(button('发送')?.disabled).toBe(true)
  await click(button('移除'))
  expect(container.textContent).not.toContain('large.pdf')
})

test('a delayed save never labels subsequent edits as saved', async () => {
  const { container } = await open()
  let finish: (response: Response) => void = () => {}
  let entered = false
  vi.stubGlobal('fetch', async (_url: string, opts: RequestInit) => {
    if (opts.method !== 'PUT') return Response.json({ csrf_token: 'local' })
    entered = true
    return new Promise<Response>(resolve => { finish = resolve })
  })
  const topic = container.querySelectorAll<HTMLInputElement>('fieldset input')[1]
  await typeInto(topic, 'older')
  await waitFor(() => expect(entered).toBe(true), 3000)
  await typeInto(topic, 'newer')
  await act(async () => { finish(Response.json({ revision: 1 })) })
  expect(container.querySelector('[role="status"]')?.textContent).not.toContain('草稿已保存')
  expect(topic.value).toBe('newer')
})

test('opening an accepted result always navigates to its sender without another submission', async () => {
  const writes: string[] = []
  vi.stubGlobal('fetch', async (url: string, opts: RequestInit) => {
    if (opts.method && opts.method !== 'GET') writes.push(url)
    return Response.json(url.startsWith('/api/outgoing') && !url.includes('/api/senders')
      ? [{ id: 'first', sender_id: 'b', sender: senders[1].email, state: 'accepted', refused: [], updated_at: new Date().toISOString() }]
      : senders)
  })
  useMailStore.setState({ composePanel: 'box' })
  const { container } = await render(<Composer />)
  for (let i = 0; i < 2; i++) {
    act(() => useMailStore.setState({ composePanel: 'box', view: { type: 'account', accountId: 'a', email: senders[0].email } }))
    await waitFor(() => expect(container.textContent).toContain('查看已发送'))
    await click(container.querySelector('article button'))
    expect(useMailStore.getState().view).toMatchObject({ type: 'favorite', category: 'sent', accountId: 'b' })
  }
  expect(writes).toEqual([])
})

test('failed upload retries only the selected file, reusing accepted files', async () => {
  const { container, button } = await open()
  const uploaded: string[][] = []
  vi.stubGlobal('fetch', async (_url: string, opts: RequestInit) => {
    if (opts.method !== 'PUT') return Response.json({ csrf_token: 'local' })
    const files = JSON.parse(String(opts.body)).files as { data?: string; name: string }[]
    uploaded.push(files.filter(f => f.data).map(f => f.name))
    return uploaded.length === 1 ? Response.json({ detail: '拒绝' }, { status: 400 }) : Response.json({ revision: uploaded.length - 1 })
  })
  const input = container.querySelector<HTMLInputElement>('[aria-label="添加附件"]')!
  Object.defineProperty(input, 'files', { value: [new File(['abc'], 'first.txt'), new File(['def'], 'second.txt')] })
  act(() => { input.dispatchEvent(new Event('change', { bubbles: true })) })
  await waitFor(() => expect(button('重试上传')?.disabled).toBe(false), 4000)
  await click(button('重试上传'))
  await waitFor(() => expect(container.textContent).toContain('草稿已保存'))
  expect(uploaded).toEqual([['first.txt'], ['second.txt'], ['first.txt']])
})

test('expired recall not offered while waiting for outbox refresh', async () => {
  vi.stubGlobal('fetch', async (url: string) => Response.json(url.startsWith('/api/outgoing') && !url.includes('/api/senders')
    ? [{ id: 'id', state: 'waiting', subject: 'due', refused: [], due_at: new Date(0).toISOString() }] : senders))
  useMailStore.setState({ composePanel: 'box' })
  const { container } = await render(<Composer />)
  await waitFor(() => expect(container.textContent).toContain('已结束撤销窗口'))
  expect(container.textContent).not.toContain('撤销发送')
})

test('outbox requests summary pages and keeps earlier rows across head refresh', async () => {
  const outgoingUrls: string[] = []
  let headVersion = 0
  const stamp = (seconds: number) => new Date(Date.UTC(2026, 0, 1, 0, 0, 0) + seconds * 1000).toISOString()
  const makeRow = (id: string, subject: string, seconds: number) => ({
    id, sender_id: 'b', sender: senders[1].email, state: 'accepted', refused: [], updated_at: stamp(seconds), subject, revision: 2,
  })
  vi.stubGlobal('fetch', async (url: string) => {
    if (url.startsWith('/api/senders')) return Response.json(senders)
    outgoingUrls.push(url)
    if (url.includes('before_updated_at')) return Response.json([makeRow('older', '旧记录', 1)])
    headVersion += 1
    if (headVersion > 1) return Response.json([makeRow('new', '新邮件', 100), ...Array.from({ length: 49 }, (_, i) => makeRow('p' + i, 's' + i, 99 - i))])
    return Response.json(Array.from({ length: 50 }, (_, i) => makeRow('p' + i, 's' + i, 99 - i)))
  })
  useMailStore.setState({ composePanel: 'box' })
  const { container } = await render(<Composer />)
  await waitFor(() => expect(container.textContent).toContain('s0'))
  expect(outgoingUrls[0]).toBe('/api/outgoing?limit=50&exclude_draft=true')
  expect(container.textContent).not.toContain('旧记录')
  await click([...container.querySelectorAll('button')].find(b => b.textContent === '加载更早邮件') ?? null)
  await waitFor(() => expect(container.textContent).toContain('旧记录'))
  expect(outgoingUrls[1]).toContain('before_updated_at=')
  expect(outgoingUrls[1]).toContain('before_id=p49')
  const { queryClient } = await import('../api/queries')
  await act(async () => { await queryClient.refetchQueries({ queryKey: ['outgoing', 'box'] }) })
  await waitFor(() => expect(container.textContent).toContain('新邮件'))
  expect(container.textContent).toContain('s49')
  expect(container.textContent).toContain('旧记录')
})

test('deleting a draft loaded from an older page does not bring it back', async () => {
  const stamp = (seconds: number) => new Date(Date.UTC(2026, 0, 1, 0, 0, 0) + seconds * 1000).toISOString()
  const makeRow = (id: string, subject: string, seconds: number) => ({
    id, sender_id: 'b', sender: senders[1].email, state: 'draft', refused: [], updated_at: stamp(seconds), subject, revision: 2,
  })
  const deleted: string[] = []
  const headRows = Array.from({ length: 100 }, (_, i) => makeRow('d' + i, '草稿' + i, 200 - i))
  const oldRows = [makeRow('old', '旧草稿', 1)]
  vi.stubGlobal('fetch', async (url: string, opts?: RequestInit) => {
    if (url.startsWith('/api/auth/me')) return Response.json({ csrf_token: 'local' })
    if (url.startsWith('/api/senders')) return Response.json(senders)
    if (opts?.method === 'DELETE') { deleted.push(url); return Response.json(true) }
    if (url.includes('before_updated_at')) return Response.json(oldRows)
    return Response.json(headRows)
  })
  vi.stubGlobal('confirm', () => true)
  useMailStore.setState({ composePanel: 'drafts' })
  const { container } = await render(<Composer />)
  await waitFor(() => expect(container.textContent).toContain('草稿0'))
  await click([...container.querySelectorAll('button')].find(b => b.textContent === '加载更早邮件') ?? null)
  await waitFor(() => expect(container.textContent).toContain('旧草稿'))
  const oldArticle = [...container.querySelectorAll('article')].find(a => a.textContent?.includes('旧草稿'))!
  await click([...oldArticle.querySelectorAll('button')].find(b => b.textContent === '删除草稿')!)
  await waitFor(() => expect(deleted.length).toBe(1))
  await waitFor(() => expect(container.textContent).not.toContain('旧草稿'))
})
