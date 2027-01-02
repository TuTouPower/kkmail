import { afterEach, expect, test, vi } from 'vitest'
import { act } from 'react'
import { cleanup, click, render, waitFor } from '../test/render'
import { useMailStore } from '../store/mailStore'
import { queryClient } from '../api/queries'
import { createThrottledInvalidator } from '../hooks/useMailCoreRealtime'
import { CodeFolder, VERIFICATION_CODES_QUERY_KEY } from './verification_codes'

afterEach(()=>{
  cleanup()
  queryClient.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  useMailStore.setState({hideCodes:true, selectedKey:null, codesOpen:false, codesAccountId:undefined})
})

test('a failed read can retry, explicit copy preserves leading zeros and failed copy hides the code',async()=>{
  const writeText=vi.fn().mockRejectedValueOnce(new Error('001234')).mockResolvedValue(undefined)
  vi.stubGlobal('navigator',{clipboard:{writeText}})
  const row={id:'one',from_address:'from@example.org',account_email:'box@example.org',
    verification:{codes:['001234','002345'],expires_at:'2026-01-01T00:00:00Z'}}
  const fetch=vi.fn().mockResolvedValueOnce(Response.json({},{status:500}))
    .mockResolvedValueOnce(Response.json({items:[row],indexing:false}))
    .mockResolvedValueOnce(Response.json({},{status:404}))
  vi.stubGlobal('fetch',fetch)
  const {container}=await render(<CodeFolder/>)
  const button=(name:string)=>[...container.querySelectorAll('button')].find(b=>b.textContent?.includes(name))!
  await waitFor(()=>expect(button('重试')).toBeTruthy())
  await click(button('重试'))
  await waitFor(()=>expect(container.textContent).toContain('已过期'))
  expect(writeText).not.toHaveBeenCalled()
  await click(button('复制码1'))
  await waitFor(()=>expect(container.textContent).toContain('复制失败'))
  expect(container.textContent).not.toContain('001234')
  await click(button('复制码2'))
  expect(writeText.mock.calls).toEqual([['001234'],['002345']])
  await click(button('from@example.org'))
  await waitFor(()=>expect(container.textContent).toContain('原信不可用'))
  expect(useMailStore.getState().selectedKey).toBeNull()
})

test('revealed codes lead each record and copy the selected candidate from digits or hidden action', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  const row = {
    id: 'one', from_address: 'very-long-sender-account-name-for-narrow-screen@example.org',
    account_email: 'box@example.org', sort_time: '2027-01-01T00:00:00Z',
    verification: { codes: ['001234', '002345'], recipient: 'alias@example.org', expires_at: '2099-01-01T00:00:00Z' },
  }
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ items: [row], indexing: false }))
    .mockResolvedValueOnce(Response.json({}, { status: 404 }))
  vi.stubGlobal('fetch', fetch)
  const { container } = await render(<CodeFolder />)
  await waitFor(() => expect(container.querySelectorAll('article')).toHaveLength(1))
  const listFetches = () => fetch.mock.calls.filter(([url]) => String(url).includes('/api/mail/verification-codes')).length
  const fetchesBeforeToggle = listFetches()
  expect(container.textContent).not.toContain('正在整理历史邮件')
  expect(container.textContent).not.toContain('001234')
  expect([...container.querySelectorAll('button.code-copy-btn')].map(button => button.textContent))
    .toEqual(['复制码1', '复制码2'])

  await click(container.querySelector('input[type="checkbox"]'))
  expect([...container.querySelectorAll('.code-digits')].map(node => node.textContent))
    .toEqual(['001234', '002345'])
  const article = container.querySelector('article')!
  expect(article.firstElementChild?.classList.contains('code-candidates')).toBe(true)
  expect(article.querySelector('.code-candidates')!.compareDocumentPosition(article.querySelector('.code-origin')!))
    .toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  expect(container.querySelector('button.code-value-btn svg')).not.toBeNull()

  await click(container.querySelectorAll('button.code-value-btn')[1])
  expect(writeText).toHaveBeenCalledWith('002345')
  await waitFor(() => expect(container.textContent).toContain('已复制'))
  expect(listFetches()).toBe(fetchesBeforeToggle)

  const writesBeforeOrigin = writeText.mock.calls.length
  await click(article.querySelector('.code-origin'))
  await waitFor(() => expect(container.textContent).toContain('原信不可用'))
  expect(writeText.mock.calls.length).toBe(writesBeforeOrigin)

  await click(container.querySelector('input[type="checkbox"]'))
  expect(container.textContent).not.toContain('001234')
  expect(container.querySelector('.code-digits')).toBeNull()
  await click(container.querySelector('button.code-copy-btn')!)
  expect(writeText).toHaveBeenLastCalledWith('001234')
  expect(listFetches()).toBe(fetchesBeforeToggle)
})

test('re-entering shows cached results immediately while a slow refresh is pending', async () => {
  const row = { id: 'a', from_address: 'a@example.org', account_email: 'box@example.org', verification: { codes: ['000123'] } }
  let resolveRefresh!: (response: Response) => void
  const pending = new Promise<Response>(resolve => { resolveRefresh = resolve })
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ items: [row], indexing: false }))
    .mockReturnValueOnce(pending)
  vi.stubGlobal('fetch', fetch)
  const first = await render(<CodeFolder />)
  await waitFor(() => expect(first.container.textContent).toContain('a@example.org'))
  await first.unmount()
  const second = await render(<CodeFolder />)
  expect(second.container.textContent).toContain('a@example.org')
  expect(fetch).toHaveBeenCalledTimes(2)
  resolveRefresh(Response.json({
    items: [{ ...row, id: 'b', from_address: 'b@example.org' }], indexing: false,
  }))
  await waitFor(() => expect(second.container.textContent).toContain('b@example.org'))
  expect(second.container.textContent).not.toContain('a@example.org')
})

test('newly indexed codes appear while open and stale refresh responses cannot restore removed records', async () => {
  const first = { id: 'a', from_address: 'a@example.org', account_email: 'box@example.org', verification: { codes: ['000123'] } }
  const newly = { id: 'b', from_address: 'b@example.org', account_email: 'box@example.org', verification: { codes: ['009876'] } }
  let resolveSlow!: (response: Response) => void
  let slowSignal: AbortSignal | undefined
  const slow = new Promise<Response>(resolve => { resolveSlow = resolve })
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ items: [], indexing: true }))
    .mockResolvedValueOnce(Response.json({ items: [first, newly], indexing: false }))
    .mockImplementationOnce((_url: string, init?: RequestInit) => {
      slowSignal = init?.signal ?? undefined
      return slow
    })
    .mockResolvedValueOnce(Response.json({ items: [], indexing: false }))
  vi.stubGlobal('fetch', fetch)
  const { container } = await render(<CodeFolder />)
  await waitFor(() => expect(container.textContent).toContain('正在整理历史邮件'))
  await waitFor(() => expect(container.textContent).toContain('b@example.org'), 3000)
  expect(container.textContent).not.toContain('正在整理历史邮件')

  await click(container.querySelector('[aria-label="刷新验证码"]'))
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(3))
  const throttler = createThrottledInvalidator(queryClient, 0)
  throttler.handleEvent('message.removed', { message_id: 'a' })
  throttler.flush()
  expect(slowSignal?.aborted).toBe(true)
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(4))
  await waitFor(() => expect(container.querySelectorAll('article')).toHaveLength(0))
  resolveSlow(Response.json({ items: [first], indexing: false }))
  await act(async () => {
    await Promise.resolve()
    await new Promise(resolve => setTimeout(resolve, 0))
  })
  expect(container.querySelectorAll('article')).toHaveLength(0)
  expect(queryClient.getQueryData(VERIFICATION_CODES_QUERY_KEY)).toBeDefined()
  throttler.cancel()
})

test('archive completion invalidates an open directory and newly indexed codes appear', async () => {
  const row = { id: 'archived', from_address: 'archived@example.org', account_email: 'box@example.org', verification: { codes: ['005432'] } }
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ items: [], indexing: false }))
    .mockResolvedValueOnce(Response.json({ items: [], indexing: true }))
    .mockResolvedValueOnce(Response.json({ items: [row], indexing: false }))
  vi.stubGlobal('fetch', fetch)
  const { container } = await render(<CodeFolder />)
  await waitFor(() => expect(container.textContent).toContain('暂无验证码'))
  const throttler = createThrottledInvalidator(queryClient, 0)
  throttler.handleEvent('archive.progress', {
    message_id: row.id, message_ids: [row.id], state: 'archive_complete', has_error: false,
  })
  throttler.flush()
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
  await waitFor(() => expect(container.textContent).toContain('正在整理历史邮件'))
  await waitFor(() => expect(container.textContent).toContain('archived@example.org'), 3000)
  expect(container.textContent).not.toContain('正在整理历史邮件')
  throttler.cancel()
})

test('hidden verification toggle sits in the header actions immediately left of compose', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ items: [], indexing: false })))
  const { container } = await render(<CodeFolder />)
  await waitFor(() => expect(container.textContent).toContain('暂无验证码'))
  const titleRow = container.querySelector('.list-title-row')!
  const actions = titleRow.querySelector('.list-primary-actions')!
  const label = [...actions.querySelectorAll('label')].find(node => node.textContent?.includes('隐藏验证码'))
  const checkbox = label?.querySelector('input[type="checkbox"]') as HTMLInputElement | null
  const compose = actions.querySelector('button[aria-label="写信"]')
  expect(label).toBeTruthy()
  expect(checkbox).not.toBeNull()
  expect(compose).not.toBeNull()
  expect(label?.nextElementSibling).toBe(compose)
  expect(checkbox!.compareDocumentPosition(compose!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(container.querySelectorAll('input[type="checkbox"]')).toHaveLength(1)
  expect(useMailStore.getState().hideCodes).toBe(true)
  await click(checkbox!)
  expect(useMailStore.getState().hideCodes).toBe(false)
  await click(checkbox!)
  expect(useMailStore.getState().hideCodes).toBe(true)
})

test('shows partial results while indexing, then allows paging and distinguishes an empty refresh',async()=>{
  const m={id:'a',from_address:'a@example.org',account_email:'box@example.org',verification:{codes:['000123']}}
  const fetch=vi.fn()
    .mockResolvedValueOnce(Response.json({items:[m],indexing:true}))
    .mockResolvedValueOnce(Response.json({items:[m],indexing:false,next_cursor:'page-2'}))
    .mockResolvedValueOnce(Response.json({items:[{...m,id:'b',from_address:'b@example.org'}],indexing:false}))
    .mockResolvedValueOnce(Response.json({items:[],indexing:false}))
  vi.stubGlobal('fetch',fetch)
  const {container}=await render(<CodeFolder/>)
  await waitFor(()=>expect(container.textContent).toContain('正在整理历史邮件'))
  expect(container.textContent).toContain('a@example.org')
  await waitFor(()=>expect(container.textContent).toContain('加载更早验证码'),3000)
  await click([...container.querySelectorAll('button')].find(b=>b.textContent==='加载更早验证码')!)
  await waitFor(()=>expect(container.textContent).toContain('b@example.org'))
  expect(fetch.mock.calls[2][0]).toContain('cursor=page-2')
  await click(container.querySelector('[aria-label="刷新验证码"]'))
  await waitFor(()=>expect(container.textContent).toContain('暂无验证码'))
  expect(container.querySelectorAll('article')).toHaveLength(0)
})

test('account filter scopes verification code pages and reloads when the account changes', async () => {
  const record = (id: string, account: string) => ({
    id, account_id: account, account_email: `${account}@example.org`,
    from_address: `${id}@example.org`, subject: '验证码通知', sort_time: '2027-01-01T00:00:00Z',
    is_read: false, verification: { codes: ['001234'] },
  })
  const requests: URL[] = []
  const fetch = vi.fn(async (url: string) => {
    const target = new URL(url, 'http://localhost')
    requests.push(target)
    const account = target.searchParams.get('account_id')
    const cursor = target.searchParams.get('cursor')
    if (account === 'acc-a') {
      return Response.json(cursor === 'cursor-a'
        ? { items: [record('a2', account)], indexing: false }
        : { items: [record('a1', account)], next_cursor: 'cursor-a', indexing: false })
    }
    if (account === 'acc-b') {
      return Response.json({ items: [record('b1', account)], indexing: false })
    }
    return Response.json({ items: [], indexing: false })
  })
  vi.stubGlobal('fetch', fetch)
  useMailStore.getState().openCodesAccount('acc-a')
  const { container } = await render(<CodeFolder />)
  await waitFor(() => expect(container.textContent).toContain('a1@example.org'))
  expect(requests[0].searchParams.get('account_id')).toBe('acc-a')
  expect(requests[0].searchParams.get('cursor')).toBeNull()

  await click([...container.querySelectorAll('button')].find(button => button.textContent === '加载更早验证码')!)
  await waitFor(() => expect(container.textContent).toContain('a2@example.org'))
  expect(requests[1].searchParams.get('account_id')).toBe('acc-a')
  expect(requests[1].searchParams.get('cursor')).toBe('cursor-a')
  expect(container.textContent).toContain('a1@example.org')

  await act(async () => { useMailStore.getState().openCodesAccount('acc-b') })
  await waitFor(() => expect(container.textContent).toContain('b1@example.org'))
  expect(container.textContent).not.toContain('a1@example.org')
  expect(container.textContent).not.toContain('a2@example.org')
  const last = requests.at(-1)!
  expect(last.searchParams.get('account_id')).toBe('acc-b')
  expect(last.searchParams.get('cursor')).toBeNull()
  expect(requests.filter(item => item.searchParams.get('account_id') === 'acc-a')).toHaveLength(2)
})
