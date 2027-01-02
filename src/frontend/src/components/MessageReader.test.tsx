// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import MessageReader from './MessageReader'
import { useMailStore } from '../store/mailStore'
import { __resetCsrfForTests } from '../api/client'
import { ALL_ACCOUNTS, queryClient, queryKeys, type MailItem } from '../api/queries'
import DOMPurify from 'dompurify'
import { cleanup, click, render, waitFor } from '../test/render'
import { clearDiagnosticLogs, getDiagnosticLogs } from '../lib/diagnostics'
import { TRANSLATION_CACHE_KEY } from '../lib/translationCache'

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function stubBrowserTranslator(translations: string[]) {
  const translate = vi.fn(async () => translations.shift() ?? '译文')
  vi.stubGlobal('Translator', {
    availability: vi.fn(async () => 'downloadable'),
    create: vi.fn(async () => ({ translate, destroy: vi.fn() })),
  })
  vi.stubGlobal('LanguageDetector', {
    availability: vi.fn(async () => 'available'),
    create: vi.fn(async () => ({
      detect: vi.fn(async () => [{ detectedLanguage: 'en', confidence: 0.99 }]),
      destroy: vi.fn(),
    })),
  })
  return translate
}

const item: MailItem = {
  id: 'm-1',
  subject: 'Quarterly report',
  from: 'Ann <ann@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: true,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const htmlItemWithImages: MailItem = {
  id: 'm-2',
  subject: 'Html with remote image',
  from: 'Bob <bob@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const htmlItemOther: MailItem = {
  id: 'm-3',
  subject: 'Second html with remote image',
  from: 'Carol <carol@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const htmlItemLightRich: MailItem = {
  id: 'm-4',
  subject: 'Light rich newsletter',
  from: 'Daily <news@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const htmlItemUnquotedImg: MailItem = {
  id: 'm-5',
  subject: 'Html with unquoted remote image',
  from: 'Dan <dan@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const htmlItemScriptOnlyImg: MailItem = {
  id: 'm-6',
  subject: 'Html with image markup only inside a script',
  from: 'Eve <eve@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const failedItem: MailItem = {
  id: 'm-failed',
  subject: 'Corrupted MIME Email',
  from: 'Bad <bad@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const failedItemWithSnippet: MailItem = {
  id: 'm-failed-snippet',
  subject: 'Failed MIME with Snippet',
  from: 'Bad2 <bad2@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: false,
  body_preview: 'Metadata snippet preview',
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const emptyNormalItem: MailItem = {
  id: 'm-empty',
  subject: 'Legitimate Empty Email',
  from: 'Empty <empty@x.test>',
  is_read: true,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const unarchivedItem: MailItem = {
  id: 'm-unarchived',
  subject: 'Unarchived Email',
  from: 'Unarchived <u@x.test>',
  is_read: false,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const syncFailedItem: MailItem = {
  id: 'm-sync-failed',
  subject: 'Sync Failed Email',
  from: 'Fail <f@x.test>',
  is_read: false,
  is_flagged: false,
  has_attachments: false,
  accountEmail: 'box@x.test',
  accountId: 'acc-1',
  folder: 'inbox',
}

const posts: Array<{ url: string; body: unknown }> = []
const translateCalls: Array<{ url: string; body: { segments: string[] } }> = []
let translateResponder: (body: { segments: string[] }) => Response | Promise<Response> = (body) =>
  json({ translations: body.segments.map(() => '译文'), target_lang: 'zh-CN' })
let translationEngine = 'auto'
let settingsResponder: (() => Response | Promise<Response>) | null = null
const nullDateItem = { ...item, id: 'm-null-date', date: '2026-10-20T08:00:00Z' }

beforeEach(() => {
  posts.length = 0
  translateCalls.length = 0
  translationEngine = 'auto'
  settingsResponder = null
  translateResponder = (body) => json({ translations: body.segments.map(() => '译文'), target_lang: 'zh-CN' })
  clearDiagnosticLogs()
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const u = String(url)
    if (u.endsWith('?action=conversation')) return json([])
    if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
    if (u === '/api/settings') return settingsResponder ? settingsResponder() : json({ settings: { translation_engine: translationEngine }, translation_api_key_configured: false })
    if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
    if (u === '/api/mail/translation/limits') return json({ max_segments: 500, max_chars: 20000, timeout_s: 30 })
    if (u.endsWith('/translate')) {
      const body = init.body ? JSON.parse(String(init.body)) : { segments: [] }
      translateCalls.push({ url: u, body })
      return translateResponder(body)
    }
    if (u.endsWith('/allow-remote-images')) {
      posts.push({ url: u, body: init.body ? JSON.parse(String(init.body)) : {} })
      return json({ success: true, remote_images_allowed: true })
    }
    if (u === '/api/mail/messages/msg-catie') {
      return json({
        id: 'msg-catie', account_id: 'acc-1', subject: 'Public benchmarks', from: 'catie@example.com',
        from_address: 'catie@example.com', to: [], cc: [], body_type: 'text', body: 'benchmark details',
        attachments: [], is_read: false, is_flagged: false, is_archived: true,
      })
    }
    if (u === '/api/mail/messages/m-1') {
      return json({
        id: 'm-1', account_id: 'acc-1', subject: 'Quarterly report', from_address: 'ann@x.test', from_name: 'Ann',
        from: 'Ann <ann@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T08:00:00Z', is_read: true,
        is_flagged: false, has_attachments: true, snippet: null, body: 'plain body text', body_type: 'text',
        parse_error: null, attachments: [{ id: 'att-1', name: 'r.pdf', contentType: 'application/pdf', size: 10, is_inline: false }],
      })
    }
    if (u === '/api/mail/messages/m-null-date') {
      return json({
        id: 'm-null-date', account_id: 'acc-1', subject: 'Unknown received time', from_address: 'ann@x.test', from_name: 'Ann',
        from: 'Ann <ann@x.test>', to: 'box@x.test', cc: '', date: null, is_read: true,
        is_flagged: false, has_attachments: false, snippet: null, body: 'plain body text', body_type: 'text',
        parse_error: null, attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-2') {
      const messageAllowed = posts.some((p) => p.url.includes('/messages/m-2/allow-remote-images'))
      const senderAllowed = posts.some((p) => p.url === '/api/mail/senders/allow-remote-images')
      const allowed = messageAllowed || senderAllowed
      return json({
        id: 'm-2', account_id: 'acc-1', subject: 'Html with remote image', from_address: 'bob@x.test', from_name: 'Bob',
        from: 'Bob <bob@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T09:00:00Z', is_read: true,
        is_flagged: false, has_attachments: false, snippet: null,
        body: '<p>Remote image mail</p><img src="https://tracker.test/pixel.png">', body_type: 'html',
        parse_error: null, attachments: [],
        remote_images_allowed: allowed, remote_images_message_allowed: messageAllowed, remote_images_sender_allowed: senderAllowed,
        can_allow_sender: true,
        remote_images: allowed
          ? [{ url: 'https://tracker.test/pixel.png', proxy_url: '/api/mail/messages/m-2/remote-images?url=https%3A%2F%2Ftracker.test%2Fpixel.png&token=tok' }]
          : [],
      })
    }
    if (u === '/api/mail/messages/m-3') {
      return json({
        id: 'm-3', account_id: 'acc-1', subject: 'Second html with remote image', from_address: 'carol@x.test', from_name: 'Carol',
        from: 'Carol <carol@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T10:00:00Z', is_read: true,
        is_flagged: false, has_attachments: false, snippet: null,
        body: '<p>Another remote image</p><img src="https://tracker.test/other.png">', body_type: 'html',
        parse_error: null, attachments: [], remote_images_allowed: false,
        remote_images_message_allowed: false, remote_images_sender_allowed: false, can_allow_sender: true,
      })
    }
    if (u === '/api/mail/messages/m-5') {
      return json({
        id: 'm-5', account_id: 'acc-1', subject: 'Html with unquoted remote image', from_address: 'dan@x.test', from_name: 'Dan',
        from: 'Dan <dan@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T11:30:00Z', is_read: true,
        is_flagged: false, has_attachments: false, snippet: null,
        body: '<p>Unquoted remote image</p><img src=https://tracker.test/unquoted.png>', body_type: 'html',
        parse_error: null, attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-6') {
      return json({
        id: 'm-6', account_id: 'acc-1', subject: 'Html with image markup only inside a script', from_address: 'eve@x.test', from_name: 'Eve',
        from: 'Eve <eve@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T11:45:00Z', is_read: true,
        is_flagged: false, has_attachments: false, snippet: null,
        body: '<p>No real image</p><script>var s = \'<img src="https://tracker.test/fake.png">\'</script>', body_type: 'html',
        parse_error: null, attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-4') {
      return json({
        id: 'm-4', account_id: 'acc-1', subject: 'Light rich newsletter', from_address: 'news@x.test', from_name: 'Daily',
        from: 'Daily <news@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T11:00:00Z', is_read: true,
        is_flagged: false, has_attachments: false, snippet: null,
        body: '<div style="background-color: #ffffff; color: #111111;"><p>Rich article</p></div>', body_type: 'html',
        parse_error: null, attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-failed') {
      return json({
        id: 'm-failed', account_id: 'acc-1', subject: 'Corrupted MIME Email', from_address: 'bad@x.test', from_name: 'Bad',
        from: 'Bad <bad@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T12:00:00Z', is_read: true,
        is_flagged: false, has_attachments: false, snippet: null,
        body: '', body_type: 'empty',
        parse_error: 'body_decode_failed: UnicodeDecodeError: invalid start byte', attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-failed-snippet') {
      return json({
        id: 'm-failed-snippet', account_id: 'acc-1', subject: 'Failed MIME with Snippet', from_address: 'bad2@x.test', from_name: 'Bad2',
        from: 'Bad2 <bad2@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T13:00:00Z', is_read: true,
        is_flagged: false, has_attachments: false, snippet: 'Metadata snippet preview',
        body: '', body_type: 'empty',
        parse_error: 'header_defect in From: UndecodableBytesDefect', attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-empty') {
      return json({
        id: 'm-empty', account_id: 'acc-1', subject: 'Legitimate Empty Email', from_address: 'empty@x.test', from_name: 'Empty',
        from: 'Empty <empty@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T14:00:00Z', is_read: true,
        is_flagged: false, has_attachments: false, snippet: null,
        body: '', body_type: 'empty',
        parse_error: null, is_archived: true, attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-unarchived') {
      return json({
        id: 'm-unarchived', account_id: 'acc-1', subject: 'Unarchived Email', from_address: 'u@x.test', from_name: 'Unarchived',
        from: 'Unarchived <u@x.test>', to: 'box@x.test', cc: '', date: '2018-10-26T12:00:00Z', is_read: false,
        is_flagged: false, has_attachments: false, snippet: 'Snippet',
        body: '', body_type: 'empty',
        parse_error: null, is_archived: false, attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-unarchived/sync-body' && init.method === 'POST') {
      return json({
        id: 'm-unarchived', account_id: 'acc-1', subject: 'Unarchived Email', from_address: 'u@x.test', from_name: 'Unarchived',
        from: 'Unarchived <u@x.test>', to: 'box@x.test', cc: '', date: '2018-10-26T12:00:00Z', is_read: false,
        is_flagged: false, has_attachments: false, snippet: 'Snippet',
        body: '<p>Instant fetched on-demand body</p>', body_type: 'html',
        parse_error: null, is_archived: true, attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-sync-failed') {
      return json({
        id: 'm-sync-failed', account_id: 'acc-1', subject: 'Sync Failed Email', from_address: 'f@x.test', from_name: 'Fail',
        from: 'Fail <f@x.test>', to: 'box@x.test', cc: '', date: '2018-10-26T12:00:00Z', is_read: false,
        is_flagged: false, has_attachments: false, snippet: null,
        body: '', body_type: 'empty',
        parse_error: null, is_archived: false, attachments: [],
      })
    }
    if (u === '/api/mail/messages/m-sync-failed/sync-body' && init.method === 'POST') {
      return json({ detail: 'Remote connection timeout' }, 500)
    }
    if (init.method === 'POST') {
      posts.push({ url: u, body: JSON.parse(String(init.body)) })
      return json({ id: 'm-1', account_id: 'acc-1', operation_id: 'op', is_flagged: true, success: true })
    }
    return json({ detail: 'unexpected' }, 404)
  }))
  queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [item, nullDateItem, htmlItemWithImages, htmlItemOther, htmlItemLightRich, htmlItemUnquotedImg, htmlItemScriptOnlyImg, failedItem, failedItemWithSnippet, emptyNormalItem, unarchivedItem, syncFailedItem])
  useMailStore.setState({ selectedKey: 'm-1', theme: 'dark', threadEnabled: true })
})

afterEach(() => {
  cleanup()
  clearDiagnosticLogs()
  vi.unstubAllGlobals()
  __resetCsrfForTests()
})

describe('<MessageReader />', () => {
  it('subscribes to the query cache once across re-renders and still tracks selected-mail changes (F1)', async () => {
    const cache = queryClient.getQueryCache()
    const originalSubscribe = cache.subscribe.bind(cache)
    let subscribeCount = 0
    cache.subscribe = ((listener: Parameters<typeof originalSubscribe>[0]) => {
      subscribeCount += 1
      return originalSubscribe(listener)
    }) as typeof cache.subscribe
    try {
      const { container } = await render(<MessageReader />)
      // Force several re-renders through unrelated store updates.
      for (const theme of ['light', 'dark', 'light', 'dark'] as const) {
        act(() => { useMailStore.setState({ theme }) })
      }
      expect(subscribeCount).toBe(1)
      // Selected-mail cache changes still propagate to the reader: the
      // read-state button renders the cached item's is_read.
      expect(container.querySelector('[aria-label="标为未读"]')).not.toBeNull()
      act(() => {
        queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [{ ...item, is_read: false }])
      })
      await waitFor(() => {
        expect(container.querySelector('[aria-label="标为已读"]')).not.toBeNull()
      })
    } finally {
      cache.subscribe = originalSubscribe
    }
  })

  it('renders sender and recipient groups inside one wrapping address row', async () => {
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：box@x.test'))
    const row = container.querySelector('.reader-address-row')
    expect(row).not.toBeNull()
    expect(row?.querySelector('.reader-sender-address')?.textContent).toContain('发件人：ann@x.test')
    expect(row?.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：box@x.test')
  })

  it('collapses every reader toolbar action into the more menu in compact mode', async () => {
    const original = globalThis.ResizeObserver
    class CompactResizeObserver {
      private readonly callback: ResizeObserverCallback
      constructor(callback: ResizeObserverCallback) { this.callback = callback }
      observe(target: Element) {
        this.callback([{ target, contentRect: { width: 360 } } as ResizeObserverEntry], this as unknown as ResizeObserver)
      }
      disconnect() {}
    }
    vi.stubGlobal('ResizeObserver', CompactResizeObserver)
    try {
      const { container } = await render(<MessageReader />)
      await waitFor(() => expect(container.querySelector('[aria-label="更多操作"]')).not.toBeNull())
      const toolbarActions = container.querySelector('.reader-toolbar-actions')!
      expect([...toolbarActions.querySelectorAll(':scope > button')].map(button => button.getAttribute('aria-label'))).toEqual(['更多操作'])
      expect(toolbarActions.querySelector('[aria-label="回复"]')).toBeNull()
      expect(toolbarActions.querySelector('[aria-label="转发"]')).toBeNull()
      await click(toolbarActions.querySelector('[aria-label="更多操作"]')!)
      const labels = [...document.body.querySelectorAll('.reader-overflow button')].map(button => button.getAttribute('aria-label'))
      expect(labels).toEqual(expect.arrayContaining([
        '复制邮件链接', '查看原始邮件', '回复', '回复全部', '转发',
        '翻译邮件正文', '标为未读', '移到废纸篓（删除）', '标记邮件',
      ]))
    } finally {
      if (original) vi.stubGlobal('ResizeObserver', original)
      else vi.unstubAllGlobals()
    }
  })

  it('re-renders when a cached field outside id/is_flagged/is_read/subject changes (A123)', async () => {
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：box@x.test'))
    expect(container.querySelector('.reader-recipient-account')).toBeNull()
    // accountEmail is rendered near recipients when it differs from the To address.
    act(() => {
      queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [{ ...item, accountEmail: 'other@x.test' }])
    })
    // Assert synchronously: the snapshot change itself must drive the
    // re-render. (A waitFor would mask the bug — any incidental later
    // re-render picks up the fresh row from the cache scan.)
    expect(container.querySelector('.reader-recipient-account')?.textContent).toBe('收件账号：other@x.test')
  })

  it('keeps toolbar actions in the shared non-overlay contract', async () => {
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')).not.toBeNull())
    expect(container.querySelector('.reader-toolbar')?.classList.contains('app-toolbar')).toBe(true)
    expect(container.querySelector('.reader-toolbar-actions')?.classList.contains('app-toolbar-actions')).toBe(true)
  })

  it('keeps an unknown detail date blank instead of falling back to the selected row date', async () => {
    useMailStore.setState({ selectedKey: 'm-null-date' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => {
      const senderHeader = container.querySelector('[data-ui="MR06"]')?.parentElement
      expect(senderHeader?.textContent).not.toContain('2026')
    })
  })

  it('renders only loading while detail is pending, even with an HTML preview', async () => {
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [{ ...item, body_preview: '<html>Hidden preview</html>' }])
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) =>
      String(url) === '/api/mail/messages/m-1'
        ? new Promise<Response>(() => {})
        : originalFetch(url, init),
    ))
    const { container } = await render(<MessageReader />)
    expect(container.textContent).toContain('正在加载正文…')
    expect(container.textContent).not.toContain('Hidden preview')
    expect(container.querySelector('[data-ui="MR07"]')).toBeNull()
    expect(container.querySelector('.reader-recipient-account')).toBeNull()
    expect(container.querySelector('.email-body')).toBeNull()
    expect(container.querySelector('.empty-body-placeholder')).toBeNull()
  })

  // A293 replaces the old inline-sync text assertion; the unarchived message remains empty while POST is pending.
  it('shows submission feedback while an unarchived body remains empty (A293)', async () => {
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [{ ...unarchivedItem, body_preview: '<html><head><meta charset="utf-8"></head><body>Hidden preview</body></html>' }])
    useMailStore.setState({ selectedKey: 'm-unarchived' })
    const originalFetch = globalThis.fetch
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/sync-body')) return new Promise<Response>(() => {})
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-unarchived') return response
      return json({ ...await response.json(), is_archived: false })
    })
    vi.stubGlobal('fetch', fetchMock)
    const { container } = await render(<MessageReader />)
    await waitFor(() => {
      expect(container.querySelector('.empty-body-placeholder')).not.toBeNull()
      expect(container.textContent).toContain('正在提交正文同步任务…')
    })
    expect(container.textContent).not.toContain('Hidden preview')
    expect(container.querySelector('.email-body')).toBeNull()
    expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/sync-body'))).toHaveLength(1)
  })

  it.each([true, null])('keeps empty archived-state bodies blank (archived=%s)', async (archived) => {
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [{ ...unarchivedItem, body_preview: '<html><body>Hidden preview</body></html>' }])
    useMailStore.setState({ selectedKey: 'm-unarchived' })
    const originalFetch = globalThis.fetch
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/sync-body')) return new Promise<Response>(() => {})
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-unarchived') return response
      return json({ ...await response.json(), is_archived: archived })
    })
    vi.stubGlobal('fetch', fetchMock)
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')).not.toBeNull())
    await waitFor(() => expect(container.textContent).toContain('Unarchived Email'))
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url) === '/api/mail/messages/m-unarchived')).toBe(true))
    expect(container.querySelector('.empty-body-placeholder')).toBeNull()
    expect(container.textContent).not.toContain('邮件正文尚未完成同步')
    expect(container.textContent).not.toContain('Hidden preview')
    expect(container.querySelector('.email-body')).toBeNull()
    expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith('/sync-body'))).toHaveLength(0)
  })

  // t048 已修复：原 t026 断言 parse_error 与正文互斥的旧语义已由 t048 允许告警与可读正文并存的新契约替代，移除旧互斥测试
  it.each(['text', 'html'])('renders both parse error alert and readable body when body is non-empty (AC-002)', async (bodyType) => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-1') return response
      return json({ ...await response.json(), body: '<p>Readable partial content</p>', body_type: bodyType, parse_error: 'MIME parsing failed' })
    }))
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.textContent).toContain('MIME parsing failed'))
    expect(container.querySelector('[data-ui="MR-PARSE-ERROR"]')).not.toBeNull()
    expect(container.querySelector('.email-body')).not.toBeNull()
    expect(container.querySelector('.empty-body-placeholder')).toBeNull()
    if (bodyType === 'text') {
      expect(container.textContent).toContain('Readable partial content')
    } else {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).toContain('Readable partial content')
    }
  })

  it('renders only parse error alert and no empty body placeholder when body is empty (AC-002)', async () => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-1') return response
      return json({ ...await response.json(), body: '', body_type: 'text', parse_error: 'MIME parsing failed' })
    }))
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.textContent).toContain('MIME parsing failed'))
    expect(container.querySelector('[data-ui="MR-PARSE-ERROR"]')).not.toBeNull()
    expect(container.querySelector('.email-body')).toBeNull()
    expect(container.querySelector('.empty-body-placeholder')).toBeNull()
  })

  it('shows a safe detail error and logs the backend message to diagnostics', async () => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) =>
      String(url) === '/api/mail/messages/m-1'
        ? Promise.resolve(json({ detail: 'Detail request failed token=detail-secret' }, 500))
        : originalFetch(url, init),
    ))
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.textContent).toContain('邮件正文加载失败'))
    expect(container.textContent).not.toContain('Detail request failed')
    expect(container.textContent).not.toContain('detail-secret')
    const detailError = getDiagnosticLogs().find(entry => entry.message === '邮件详情加载失败')
    expect(detailError?.context?.error).toContain('Detail request failed token=[REDACTED]')
    expect(detailError?.context?.error).not.toContain('detail-secret')
    expect(detailError?.context?.message_id).toBe('m-1')
    expect(container.querySelector('[data-ui="MR07"]')).toBeNull()
    expect(container.querySelector('.reader-recipient-account')).toBeNull()
    expect(container.querySelector('.email-body')).toBeNull()
    expect(container.querySelector('.empty-body-placeholder')).toBeNull()
  })

  it('renders the text body and attachment links by UUID with formatted size', async () => {
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('plain body text'))
    const link = container.querySelector('.attachment-list a') as HTMLAnchorElement
    expect(link.getAttribute('href')).toBe('/api/mail/attachments/att-1')
    expect(link.getAttribute('download')).toBe('r.pdf')
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.querySelector('small')?.textContent).toBe('10 B')
  })

  it('does not duplicate verification code controls above the email body', async () => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-1') return response
      return json({
        ...await response.json(),
        body: 'Your verification code is 123456.',
        body_type: 'text',
        verification: { codes: ['123456'] },
      })
    }))
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('Your verification code is 123456.'))
    expect(container.querySelector('[aria-label^="复制验证码"]')).toBeNull()
  })

  it('masks and reveals verification codes immediately in the reader title', async () => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const target = String(url)
      if (target === '/api/mail/messages/m-code') {
        return json({
          id: 'm-code', account_id: 'acc-1', subject: 'Your code 123456', from_address: 'ann@x.test', from_name: 'Ann',
          from: 'Ann <ann@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T08:00:00Z', is_read: true,
          is_flagged: false, has_attachments: false, snippet: null, body: 'Your verification code is 123456.',
          body_type: 'text', parse_error: null, verification: { codes: ['123456'] }, attachments: [],
        })
      }
      return originalFetch(url, init)
    }))
    const codeItem = { ...item, id: 'm-code', subject: 'Your code 123456', codes: ['123456'] }
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [codeItem])
    useMailStore.setState({ selectedKey: 'm-code', hideCodes: true })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR05"]')?.textContent).toBe('Your code ••••••'))
    act(() => useMailStore.getState().setHideCodes(false))
    await waitFor(() => expect(container.querySelector('[data-ui="MR05"]')?.textContent).toBe('Your code 123456'))
    act(() => useMailStore.getState().setHideCodes(true))
    await waitFor(() => expect(container.querySelector('[data-ui="MR05"]')?.textContent).toBe('Your code ••••••'))
  })

  it('does not run DOMPurify sanitization or classification for a plain-text body (A255)', async () => {
    const sanitize = vi.spyOn(DOMPurify, 'sanitize')
    try {
      const { container } = await render(<MessageReader />)
      await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('plain body text'))
      // m-1 is body_type 'text': prepareMailHtml (sanitize + colour
      // classification) is only meaningful for the HTML iframe path.
      expect(sanitize).not.toHaveBeenCalled()
    } finally {
      sanitize.mockRestore()
    }
  })

  it('renders sender email address between MR06 and MR07', async () => {
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR06"]')?.textContent).toBe('Ann'))
    expect(container.textContent).toContain('发件人：ann@x.test')
    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：box@x.test'))
  })

  it('omits the account label when To already matches the owning account and shows it near recipients otherwise (AC-0007)', async () => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-1') return response
      return json({ ...await response.json(), to: 'box@x.test', to_addresses: [{ name: null, address: 'box@x.test' }] })
    }))
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：box@x.test'))
    expect(container.textContent).not.toContain('账户信息')
    expect(container.querySelector('details.reader-account')).toBeNull()
    expect(container.querySelector('.reader-recipient-account')).toBeNull()
    expect(container.querySelector('[data-ui="MR07"] button[aria-label="复制邮箱地址 box@x.test"]')).not.toBeNull()
  })

  it('copies reader ownership, sender, each recipient and cc address without changing selection', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-1') return response
      return json({
        ...await response.json(),
        to: '"Doe, Jane" <jane@example.test>, Ops <ops@example.test>, malformed recipient',
        cc: 'Copy <copy@example.test>',
        to_addresses: [
          { name: 'Doe, Jane', address: 'jane@example.test' },
          { name: 'Ops', address: 'ops@example.test' },
          { name: null, address: null, text: 'malformed recipient' },
        ],
        cc_addresses: [{ name: 'Copy', address: 'copy@example.test' }],
      })
    }))
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')?.textContent).toContain('jane@example.test'))

    for (const address of ['box@x.test', 'ann@x.test', 'jane@example.test', 'ops@example.test', 'copy@example.test']) {
      await click(container.querySelector(`button[aria-label="复制邮箱地址 ${address}"]`))
      await waitFor(() => expect(document.body.querySelector('[role="status"]')?.textContent).toBe('已复制地址'))
      expect(writeText).toHaveBeenLastCalledWith(address)
      expect(useMailStore.getState().selectedKey).toBe('m-1')
    }
    expect(container.querySelector('[data-ui="MR07"]')?.textContent).toContain('malformed recipient')
    expect(container.querySelector('[data-ui="MR07"]')?.textContent).toContain('"Doe, Jane" <jane@example.test>')
    expect(container.querySelector('[data-ui="MR07"] button[aria-label*="malformed"]')).toBeNull()
  })

  it('renders only API-provided recipients and keeps account ownership separate', async () => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-1') return response
      return json({ ...await response.json(), to: 'first@x.test, second@x.test' })
    }))
    const { container } = await render(<MessageReader />)

    await waitFor(() => {
      expect(container.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：first@x.test, second@x.test收件账号：box@x.test')
    })
    expect(container.querySelector('.reader-recipient-account')?.textContent).toBe('收件账号：box@x.test')
  })

  it.each([
    ['empty To with Bcc only', { to: '', bcc: 'blind-copy@x.test' }],
    ['missing To with Bcc only', { bcc: 'blind-copy@x.test' }],
  ])('does not infer a recipient from account or Bcc when To is %s', async (_label, recipientFields) => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await originalFetch(url, init)
      if (String(url) !== '/api/mail/messages/m-1') return response
      const detail: Record<string, unknown> = { ...await response.json(), ...recipientFields }
      if (!Object.hasOwn(recipientFields, 'to')) delete detail.to
      return json(detail)
    }))
    const { container } = await render(<MessageReader />)

    await waitFor(() => {
      expect(container.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：收件账号：box@x.test')
    })
    expect(container.querySelector('[data-ui="MR07"] .reader-address-item:first-child')?.textContent).toBe('收件人：')
    expect(container.querySelector('.reader-recipient-account')?.textContent).toBe('收件账号：box@x.test')
    expect(container.querySelector('[data-ui="MR07"]')?.textContent).not.toContain('blind-copy@x.test')
  })

  it('does not retain the previous message recipient after switching to a message without To', async () => {
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      const response = await originalFetch(url, init)
      if (String(url) === '/api/mail/messages/m-1') {
        return json({ ...await response.json(), to: 'first@x.test' })
      }
      if (String(url) === '/api/mail/messages/m-2') {
        return json({ ...await response.json(), to: '', bcc: 'blind-copy@x.test' })
      }
      return response
    }))
    const { container } = await render(<MessageReader />)
    await waitFor(() => {
      expect(container.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：first@x.test收件账号：box@x.test')
    })

    act(() => useMailStore.setState({ selectedKey: 'm-2' }))
    await waitFor(() => {
      expect(container.querySelector('[data-ui="MR07"]')?.textContent).toBe('收件人：收件账号：box@x.test')
    })
    expect(container.querySelector('[data-ui="MR07"]')?.textContent).not.toContain('first@x.test')
  })

  it('does not render placeholder compose/reply/forward actions in reader toolbar', async () => {
    const { container } = await render(<MessageReader />)
    expect(container.querySelector('[aria-label=回复]')).toBeNull()
    expect(container.querySelector('[aria-label=回复所有人]')).toBeNull()
    expect(container.querySelector('[aria-label=转发]')).toBeNull()
  })

  it('toggles read/unread status on the same button based on current state (AC-002)', async () => {
    const { container } = await render(<MessageReader />)
    // item is_read is true initially -> button should be "标为未读" and clickable
    const unreadBtn = container.querySelector('[aria-label=标为未读]') as HTMLButtonElement
    expect(unreadBtn).not.toBeNull()
    expect(unreadBtn.disabled).toBe(false)

    await click(unreadBtn)
    await waitFor(() => expect(posts).toContainEqual({ url: '/api/mail/messages/m-1/read', body: { is_read: false } }))
    expect(queryClient.getQueryData<MailItem[]>(queryKeys.inbox(ALL_ACCOUNTS))?.[0].is_read).toBe(false)

    // After state becomes unread -> button should switch to "标为已读"
    await waitFor(() => expect(container.querySelector('[aria-label=标为已读]')).not.toBeNull())
    const markReadBtn = container.querySelector('[aria-label=标为已读]') as HTMLButtonElement
    await click(markReadBtn)
    await waitFor(() => expect(posts).toContainEqual({ url: '/api/mail/messages/m-1/read', body: { is_read: true } }))
  })

  it('default thread expansion preserves the current flag target and list order', async () => {
    const previous = globalThis.fetch
    vi.stubGlobal('fetch', (url: string, init: RequestInit) =>
      url.includes('/original/m-1?action=conversation') ? json([
        { id: 'm-2', sender: 'other@example.org', subject: 'previous', text: 'older' },
        { id: 'm-1', sender: 'current@example.org', subject: 'current', text: 'newer' },
      ]) : previous(url, init))
    const key = queryKeys.inbox(ALL_ACCOUNTS)
    const rows = () => queryClient.getQueryData<MailItem[]>(key)!
    const order = rows().map(r => [r.accountId, r.id])
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[aria-label="单封模式"]')?.getAttribute('aria-pressed')).toBe('true'))
    await waitFor(() => expect(container.textContent).toContain('previous'))
    await click(container.querySelector('[aria-label=邮件会话] summary'))
    await click(container.querySelector('[aria-label=标记邮件]'))
    await waitFor(() => expect(posts).toEqual([{ url: '/api/mail/messages/m-1/flag', body: { is_flagged: true } }]))
    await waitFor(() => expect(rows().filter(r => r.is_flagged).map(r => r.id)).toEqual(['m-1']))
    await click(container.querySelector('[aria-label="单封模式"]'))
    expect(container.querySelector('[aria-label="邮件会话"]')).toBeNull()
    expect(useMailStore.getState().selectedKey).toBe('m-1')
    expect(rows().map(r => [r.accountId, r.id])).toEqual(order)
  })

  it('flag button posts is_flagged=true and updates the cached row', async () => {
    const { container } = await render(<MessageReader />)
    await click(container.querySelector('[aria-label=标记邮件]'))
    await waitFor(() => expect(posts).toEqual([{ url: '/api/mail/messages/m-1/flag', body: { is_flagged: true } }]))
    expect(queryClient.getQueryData<MailItem[]>(queryKeys.inbox(ALL_ACCOUNTS))?.[0].is_flagged).toBe(true)
    await waitFor(() => expect(container.querySelector('[aria-label=取消标记]')).not.toBeNull())
  })

  it('t0284 AC-0001~AC-0003: shows one toolbar image icon, stateful menu, keyboard and in-place authorization', async () => {
    useMailStore.setState({ selectedKey: 'm-2' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.querySelector('[data-ui="MR16"]')).not.toBeNull())
    expect(container.querySelector('.remote-image-notice')).toBeNull()
    expect(container.querySelector('[data-ui=MR12]')).toBeNull()
    expect(container.querySelector('[data-ui=MR13]')).toBeNull()
    expect(container.querySelector('[aria-label=更多图片选项]')).toBeNull()
    expect(container.querySelector('.remote-image-arrow')).toBeNull()
    const trigger = () => container.querySelector('[data-ui="MR16"]') as HTMLButtonElement
    expect(trigger().classList.contains('reader-action')).toBe(true)
    expect(trigger().getAttribute('data-image-state')).toBe('blocked')
    expect(trigger().getAttribute('title')).toBe('远程图片已拦截')
    expect(trigger().getAttribute('aria-label')).toBe('远程图片已拦截')
    const imageSvg = trigger().querySelector('svg')
    const replySvg = container.querySelector('[aria-label="回复"] svg')
    expect(imageSvg?.getAttribute('width')).toBe('17')
    expect(imageSvg?.getAttribute('height')).toBe('17')
    expect(replySvg?.getAttribute('width')).toBe('17')
    expect(replySvg?.getAttribute('height')).toBe('17')
    expect(imageSvg?.classList.contains('lucide-image-off')).toBe(true)
    expect(container.querySelector('.reader-toolbar-actions [data-ui="MR16"]')).toBe(trigger())

    const iframeBeforeMenu = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
    const srcdocBeforeMenu = iframeBeforeMenu.srcdoc
    expect(srcdocBeforeMenu).not.toContain('/remote-images?url=')
    await click(trigger())
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    expect(trigger().getAttribute('aria-expanded')).toBe('true')
    expect(posts).toHaveLength(0)
    expect(iframeBeforeMenu.srcdoc).toBe(srcdocBeforeMenu)
    expect((container.querySelector('iframe.email-body-frame') as HTMLIFrameElement).srcdoc).not.toContain('/remote-images?url=')
    expect([...document.querySelectorAll('[role=menu] [role=menuitem]')].map((n) => n.textContent)).toEqual(['仅加载本封图片', '始终允许此发件人'])
    await waitFor(() => expect(document.activeElement?.textContent).toBe('仅加载本封图片'))
    await act(async () => {
      document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    })
    expect(document.activeElement?.textContent).toBe('始终允许此发件人')
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    })
    await waitFor(() => expect(document.querySelector('[role=menu]')).toBeNull())
    expect(document.activeElement).toBe(trigger())

    await click(trigger())
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    const messageItem = [...document.querySelectorAll('[role=menuitem]')].find((node) => node.textContent === '仅加载本封图片')
    await click(messageItem!)
    await waitFor(() => {
      expect(posts.some((p) => p.url === '/api/mail/messages/m-2/allow-remote-images')).toBe(true)
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).toContain('/api/mail/messages/m-2/remote-images')
      expect(trigger().getAttribute('data-image-state')).toBe('message')
    })
    expect(trigger().getAttribute('title')).toBe('已允许本封图片')
    expect(trigger().getAttribute('aria-label')).toBe('已允许本封图片')
    expect(trigger().querySelector('svg')?.classList.contains('lucide-image')).toBe(true)
    expect(container.querySelector('.reader-toolbar-actions [data-ui="MR16"]')).toBe(trigger())

    await click(trigger())
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    expect([...document.querySelectorAll('[role=menu] [role=menuitem]')].map((n) => n.textContent)).toEqual(['始终允许此发件人'])
    await click(document.querySelector('[role=menuitem]'))
    await waitFor(() => {
      expect(posts.some((p) => p.url === '/api/mail/senders/allow-remote-images')).toBe(true)
      expect(trigger().getAttribute('data-image-state')).toBe('sender')
    })
    expect(trigger().getAttribute('title')).toBe('已允许此发件人的图片')
    expect(trigger().getAttribute('aria-label')).toBe('已允许此发件人的图片')
    expect(trigger().querySelector('svg')?.classList.contains('lucide-images')).toBe(true)
    await click(trigger())
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    expect([...document.querySelectorAll('[role=menu] [role=menuitem]')].map((n) => n.textContent)).toEqual(['已允许此发件人的图片'])

    await act(async () => { useMailStore.setState({ selectedKey: 'm-3' }) })
    await waitFor(() => expect(trigger().getAttribute('data-image-state')).toBe('blocked'))
    expect(trigger().getAttribute('title')).toBe('远程图片已拦截')
    const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
    expect(iframe.srcdoc).not.toContain('img-src https:')
  })

  it('shows the image icon for an unquoted img src but not for markup stripped inside a script (A277)', async () => {
    useMailStore.setState({ selectedKey: 'm-5' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR16"]')).not.toBeNull())
    expect(container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('blocked')
    const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
    expect(iframe.srcdoc).toContain('https://tracker.test/unquoted.png')
    expect(iframe.srcdoc).not.toContain('img-src https:')

    useMailStore.setState({ selectedKey: 'm-6' })
    await waitFor(() => {
      const frame = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement | null
      expect(frame?.srcdoc).toContain('No real image')
    })
    expect(container.querySelector('[data-ui="MR16"]')).toBeNull()
    expect((container.querySelector('iframe.email-body-frame') as HTMLIFrameElement).srcdoc).not.toContain('tracker.test')
  })

  // t065: 保持此测试覆盖“保留原色纸张”时的白底纸张卡片渲染（AC-004/AC-006）
  it('renders explicit fixed-light html inside an isolated white paper card in dark mode when original view is selected (AC-004, AC-006)', async () => {
    useMailStore.setState({ selectedKey: 'm-4', theme: 'dark', mailBodyDarkMode: 'original' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.querySelector('.mail-paper-card')).not.toBeNull())
    const paperCard = container.querySelector('.mail-paper-card') as HTMLDivElement
    expect(paperCard.getAttribute('style')).toContain('background: rgb(255, 255, 255)')
    const iframe = paperCard.querySelector('iframe.email-body-frame') as HTMLIFrameElement
    expect(iframe).not.toBeNull()
    expect(iframe.srcdoc).toContain('background:#ffffff')
    expect(iframe.srcdoc).not.toContain('filter:invert')

    // Switch theme to light: paper card is not used in light mode, background updates
    useMailStore.setState({ theme: 'light' })
    await waitFor(() => expect(container.querySelector('.mail-paper-card')).toBeNull())
    const lightIframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
    expect(lightIframe.srcdoc).toContain('background:#ffffff')
  })

  it('renders explicit fixed-light html with smart dark inversion and no white paper card by default in dark mode (AC-001, AC-002)', async () => {
    useMailStore.setState({ selectedKey: 'm-4', theme: 'dark', mailBodyDarkMode: 'smart' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.querySelector('iframe.email-body-frame')).not.toBeNull())
    expect(container.querySelector('.mail-paper-card')).toBeNull()
    const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
    expect(iframe.srcdoc).toContain('html{filter:invert(100%) hue-rotate(180deg);background:#ffffff}')
  })

  it('toggles between smart dark inversion and original paper card view in dark mode, and hides toggle in light mode (AC-004, AC-005)', async () => {
    useMailStore.setState({ selectedKey: 'm-4', theme: 'dark', mailBodyDarkMode: 'smart' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.querySelector('iframe.email-body-frame')).not.toBeNull())
    // Toggle button should be visible in dark mode for light html mail
    const toggleBtn = container.querySelector('button[aria-label="切换原样/深色视图"]') as HTMLButtonElement
    expect(toggleBtn).not.toBeNull()
    expect(toggleBtn.title).toBe('查看原样视图')
    expect(container.querySelector('.mail-paper-card')).toBeNull()

    // Click to switch to original paper view
    await click(toggleBtn)
    await waitFor(() => expect(container.querySelector('.mail-paper-card')).not.toBeNull())
    expect(toggleBtn.title).toBe('切换至深色视图')
    const originalIframe = container.querySelector('.mail-paper-card iframe.email-body-frame') as HTMLIFrameElement
    expect(originalIframe.srcdoc).not.toContain('filter:invert')

    // Click again to restore smart dark view
    await click(toggleBtn)
    await waitFor(() => expect(container.querySelector('.mail-paper-card')).toBeNull())
    expect(toggleBtn.title).toBe('查看原样视图')
    const invertedIframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
    expect(invertedIframe.srcdoc).toContain('filter:invert')

    // Switch to light mode: toggle button must be hidden
    useMailStore.setState({ theme: 'light' })
    await waitFor(() => expect(container.querySelector('button[aria-label="切换原样/深色视图"]')).toBeNull())
  })

  it('displays clear parse error banner with reason and hides empty placeholder on failed MIME (AC-006)', async () => {
    useMailStore.setState({ selectedKey: 'm-failed' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => {
      expect(container.querySelector('[role="alert"]')).not.toBeNull()
      expect(container.textContent).toContain('邮件解析失败')
      expect(container.textContent).toContain('body_decode_failed: UnicodeDecodeError: invalid start byte')
    })
    // Must NOT mask failure with the empty body placeholder
    expect(container.textContent).not.toContain('邮件正文尚未完成同步或内容为空')
  })

  it('displays parse error even if snippet/preview exists and never masks failure (AC-006)', async () => {
    useMailStore.setState({ selectedKey: 'm-failed-snippet' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => {
      expect(container.querySelector('[role="alert"]')).not.toBeNull()
      expect(container.textContent).toContain('邮件解析失败')
      expect(container.textContent).toContain('header_defect in From: UndecodableBytesDefect')
    })
    expect(container.textContent).not.toContain('邮件正文尚未完成同步或内容为空')
  })

  it('clears error when switching to normal email and restores error on switching back (AC-007)', async () => {
    // 1. Start on failed email
    useMailStore.setState({ selectedKey: 'm-failed' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.textContent).toContain('邮件解析失败'))

    // 2. Switch to normal email
    useMailStore.setState({ selectedKey: 'm-1' })
    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    expect(container.textContent).not.toContain('邮件解析失败')
    expect(container.querySelector('[role="alert"]')).toBeNull()

    // 3. Switch back to failed email
    useMailStore.setState({ selectedKey: 'm-failed' })
    await waitFor(() => {
      expect(container.textContent).toContain('邮件解析失败')
      expect(container.querySelector('[role="alert"]')).not.toBeNull()
    })
  })

  // 旧测试 "displays empty body placeholder and not parse error for legitimate empty email (AC-007)" 已整体淘汰（AGENTS.md）：
  // p035 废除了原先将已完成归档的空邮件误判为未完成同步并展示占位提示的旧行为。新契约由下方独立用例测试。
  it('keeps a legitimately empty archived email body blank', async () => {
    useMailStore.setState({ selectedKey: 'm-empty' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')).not.toBeNull())
    await waitFor(() => expect(container.textContent).toContain('Legitimate Empty Email'))
    expect(container.querySelector('.empty-body-placeholder')).toBeNull()
    expect(container.textContent).not.toContain('邮件正文尚未完成同步')
    expect(container.textContent).not.toContain('邮件解析失败')
    expect(container.querySelector('[role="alert"]')).toBeNull()
  })

  // A293 removes the old assertion that the POST response itself contained the completed body.
  it('displays queued state and renders body after asynchronous archive completion (A293)', async () => {
    useMailStore.setState({ selectedKey: 'm-unarchived' })
    let queued = false
    let completed = false
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u.endsWith('/sync-body') && init.method === 'POST') {
        queued = true
        return json({ message_id: 'm-unarchived', job_id: 'job-1', status: 'queued' }, 202)
      }
      if (queued && u === '/api/mail/messages/m-unarchived') {
        return json({
          id: 'm-unarchived', account_id: 'acc-1', subject: 'Unarchived Email', from_address: 'u@x.test', from_name: 'Unarchived',
          from: 'Unarchived <u@x.test>', to: 'box@x.test', cc: '', date: '2018-10-26T12:00:00Z', is_read: false,
          is_flagged: false, has_attachments: false, snippet: 'Snippet',
          body: completed ? '<p>Instant fetched on-demand body</p>' : '', body_type: completed ? 'html' : 'empty',
          parse_error: null, is_archived: completed, archive_state: completed ? 'archive_complete' : 'archive_pending',
          archive_has_error: false, attachments: [],
        })
      }
      return originalFetch(url, init)
    }))
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('正文同步任务已排队'))
    completed = true
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', 'm-unarchived'] })
    })
    await waitFor(() => {
      const iframe = container.querySelector('iframe')
      expect(iframe).not.toBeNull()
      expect(iframe?.srcdoc).toContain('Instant fetched on-demand body')
    })
    expect(container.textContent).not.toContain('邮件解析失败')
  })

  it('displays error and retry button when on-demand sync fails (AC-005)', async () => {
    useMailStore.setState({ selectedKey: 'm-sync-failed' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => {
      expect(container.textContent).toContain('Remote connection timeout')
      expect(container.textContent).toContain('立即重试同步')
    })
  })

  it('shows a background archive failure from message status and offers retry (A293)', async () => {
    useMailStore.setState({ selectedKey: 'm-sync-failed' })
    let queued = false
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u.endsWith('/sync-body') && init.method === 'POST') {
        queued = true
        return json({ message_id: 'm-sync-failed', job_id: 'job-2', status: 'queued' }, 202)
      }
      if (queued && u === '/api/mail/messages/m-sync-failed') {
        return json({
          id: 'm-sync-failed', account_id: 'acc-1', subject: 'Sync Failed Email', from_address: 'f@x.test', from_name: 'Fail',
          from: 'Fail <f@x.test>', to: 'box@x.test', cc: '', date: '2018-10-26T12:00:00Z', is_read: false,
          is_flagged: false, has_attachments: false, snippet: null, body: '', body_type: 'empty',
          parse_error: null, is_archived: false, archive_state: 'archive_pending', archive_has_error: true, attachments: [],
        })
      }
      return originalFetch(url, init)
    }))
    const { container } = await render(<MessageReader />)

    await waitFor(() => {
      expect(container.textContent).toContain('正文同步失败')
      expect(container.textContent).toContain('立即重试同步')
    })
  })

  it('does not crash and renders cleanly when non-mail queries are present in QueryCache (AC-001, AC-002)', async () => {
    queryClient.setQueryData(['mail-core', 'account-folders', 'acc-1'], [
      { folder_id: 'folder-junk', name: '垃圾邮件', role: 'junk', unread_count: 2, total_count: 2 },
    ])
    queryClient.setQueryData(queryKeys.inbox('acc-1'), [
      {
        id: 'msg-catie',
        subject: 'Public benchmarks',
        from: 'catie@example.com',
        is_read: false,
        is_flagged: false,
        has_attachments: false,
        accountId: 'acc-1',
        accountEmail: 'a@x.test',
      },
    ])
    useMailStore.setState({ selectedKey: 'msg-catie' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => {
      expect(container.textContent).toContain('Public benchmarks')
      expect(container.querySelector('[role="alert"]')).toBeNull()
    })
  })

  // A293 replaces the old HTTP 200-detail response test with the accepted-job contract.
  it('stops repeated automatic POST after the asynchronous request is accepted (A293)', async () => {
    useMailStore.setState({ selectedKey: 'm-unarchived' })
    let syncCalls = 0
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u.endsWith('/sync-body') && init.method === 'POST') {
        syncCalls++
        return json({ message_id: 'm-unarchived', job_id: 'job-1', status: 'queued' }, 202)
      }
      return originalFetch(url, init)
    }))

    const { container } = await render(<MessageReader />)
    await waitFor(() => {
      expect(container.textContent).toContain('正文同步任务已排队')
    })
    // Must be bounded to exactly 1 automatic sync call, NOT looping
    expect(syncCalls).toBe(1)
  })

  it('handles idempotent complete response from sync-body without error (p048)', async () => {
    useMailStore.setState({ selectedKey: 'm-unarchived' })
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u.endsWith('/sync-body') && init.method === 'POST') {
        return json({ message_id: 'm-unarchived', status: 'complete' }, 200)
      }
      return originalFetch(url, init)
    }))

    const { container } = await render(<MessageReader />)
    await waitFor(() => {
      expect(container.textContent).not.toContain('同步邮件正文失败')
    })
  })

  it('isolates late response when switching messages before sync-body returns (p048)', async () => {
    useMailStore.setState({ selectedKey: 'm-unarchived' })
    let resolveFirstSync: (res: Response) => void
    const firstSyncPromise = new Promise<Response>((r) => { resolveFirstSync = r })

    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u.includes('m-unarchived/sync-body') && init.method === 'POST') {
        return firstSyncPromise
      }
      return originalFetch(url, init)
    }))

    const { container } = await render(<MessageReader />)
    // Switch to m-1 before m-unarchived finishes
    await act(async () => {
      useMailStore.setState({ selectedKey: 'm-1' })
      // Now resolve first sync with error
      resolveFirstSync!(json({ detail: 'Failed' }, 500))
    })

    await waitFor(() => {
      expect(container.textContent).toContain('Quarterly report')
    })
    // m-1 should NOT show sync error
    expect(container.textContent).not.toContain('同步邮件正文失败')
  })

  // R15: unlike the p048 case above (switch to an already-archived message),
  // both messages here are unarchived, so B has its own in-flight/queued body
  // state that A's late failure must not overwrite.
  it('does not let a late failure for A write syncError onto unarchived B (R15)', async () => {
    const lateA: MailItem = {
      id: 'm-late-a', subject: 'Late A', from: 'A <a@x.test>', is_read: false, is_flagged: false,
      has_attachments: false, accountEmail: 'box@x.test', accountId: 'acc-1', folder: 'inbox',
    }
    const lateB: MailItem = {
      id: 'm-late-b', subject: 'Late B', from: 'B <b@x.test>', is_read: false, is_flagged: false,
      has_attachments: false, accountEmail: 'box@x.test', accountId: 'acc-1', folder: 'inbox',
    }
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [lateA, lateB])
    useMailStore.setState({ selectedKey: 'm-late-a' })

    let resolveASync!: (res: Response) => void
    const aSyncPromise = new Promise<Response>((r) => { resolveASync = r })
    const detailFor = (m: MailItem) => json({
      id: m.id, account_id: 'acc-1', subject: m.subject, from_address: 'x@x.test', from_name: 'X',
      from: 'X <x@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T08:00:00Z', is_read: false,
      is_flagged: false, has_attachments: false, snippet: null, body: '', body_type: 'empty',
      parse_error: null, is_archived: false, attachments: [],
    })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/messages/m-late-a') return detailFor(lateA)
      if (u === '/api/mail/messages/m-late-b') return detailFor(lateB)
      if (u.includes('m-late-a/sync-body') && init.method === 'POST') return aSyncPromise
      if (u.includes('m-late-b/sync-body') && init.method === 'POST') {
        return json({ message_id: 'm-late-b', job_id: 'job-b', status: 'queued' }, 202)
      }
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.textContent).toContain('正在提交正文同步任务…'))

    // Switch to B; B's own sync is accepted as queued.
    await act(async () => { useMailStore.setState({ selectedKey: 'm-late-b' }) })
    await waitFor(() => expect(container.textContent).toContain('正文同步任务已排队'))

    // A's request now fails late — B must keep its queued state, with no error.
    await act(async () => { resolveASync(json({ detail: 'A late failure unique' }, 500)) })
    await waitFor(() => expect(container.textContent).toContain('Late B'))
    expect(container.textContent).toContain('正文同步任务已排队')
    expect(container.textContent).not.toContain('A late failure unique')
    expect(container.textContent).not.toContain('同步邮件正文失败')
  })

  // R15 generation check: A→B→A must distinguish the two A submissions; the
  // first A's late failure must not disturb the second A's in-flight state.
  it('distinguishes two A requests across an A→B→A reselection (R15)', async () => {
    const lateA: MailItem = {
      id: 'm-late-a', subject: 'Late A', from: 'A <a@x.test>', is_read: false, is_flagged: false,
      has_attachments: false, accountEmail: 'box@x.test', accountId: 'acc-1', folder: 'inbox',
    }
    const lateB: MailItem = {
      id: 'm-late-b', subject: 'Late B', from: 'B <b@x.test>', is_read: false, is_flagged: false,
      has_attachments: false, accountEmail: 'box@x.test', accountId: 'acc-1', folder: 'inbox',
    }
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [lateA, lateB])
    useMailStore.setState({ selectedKey: 'm-late-a' })

    let resolveFirstA!: (res: Response) => void
    const firstAPromise = new Promise<Response>((r) => { resolveFirstA = r })
    let aSyncCalls = 0
    const detailFor = (m: MailItem) => json({
      id: m.id, account_id: 'acc-1', subject: m.subject, from_address: 'x@x.test', from_name: 'X',
      from: 'X <x@x.test>', to: 'box@x.test', cc: '', date: '2026-10-20T08:00:00Z', is_read: false,
      is_flagged: false, has_attachments: false, snippet: null, body: '', body_type: 'empty',
      parse_error: null, is_archived: false, attachments: [],
    })
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/messages/m-late-a') return detailFor(lateA)
      if (u === '/api/mail/messages/m-late-b') return detailFor(lateB)
      if (u.includes('m-late-a/sync-body') && init.method === 'POST') {
        aSyncCalls += 1
        if (aSyncCalls === 1) return firstAPromise
        return new Promise<Response>(() => {}) // second A stays in flight
      }
      if (u.includes('m-late-b/sync-body') && init.method === 'POST') {
        return json({ message_id: 'm-late-b', job_id: 'job-b', status: 'queued' }, 202)
      }
      return json({ detail: 'unexpected' }, 404)
    }))

    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(aSyncCalls).toBe(1))

    await act(async () => { useMailStore.setState({ selectedKey: 'm-late-b' }) })
    await waitFor(() => expect(container.textContent).toContain('正文同步任务已排队'))

    await act(async () => { useMailStore.setState({ selectedKey: 'm-late-a' }) })
    await waitFor(() => expect(aSyncCalls).toBe(2))
    await waitFor(() => expect(container.textContent).toContain('正在提交正文同步任务…'))

    // The first (stale-generation) A request fails late; the second A request
    // is still submitting and must not inherit the error.
    await act(async () => { resolveFirstA(json({ detail: 'first A stale failure' }, 500)) })
    await waitFor(() => expect(container.textContent).toContain('Late A'))
    expect(container.textContent).toContain('正在提交正文同步任务…')
    expect(container.textContent).not.toContain('first A stale failure')
    expect(container.textContent).not.toContain('同步邮件正文失败')
  })

  it('allows sender remote images from the icon menu and updates the icon to stacked images (t066 AC-005, t0284 AC-0002)', async () => {
    useMailStore.setState({ selectedKey: 'm-2' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('blocked'))
    await click(container.querySelector('[data-ui="MR16"]'))
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    const senderAllowBtn = [...document.querySelectorAll('[role=menuitem]')].find((b) => b.textContent === '始终允许此发件人')
    expect(senderAllowBtn).toBeDefined()
    await click(senderAllowBtn!)

    await waitFor(() => {
      expect(posts.some((p) => p.url === '/api/mail/senders/allow-remote-images')).toBe(true)
      expect(container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('sender')
    })
    expect(document.querySelector('[role=menu]')).toBeNull()
  })

  it('preserves per-message dark mode view override across message switching and unmounts in mailStore (t066 AC-017)', async () => {
    useMailStore.setState({ theme: 'dark', mailBodyDarkMode: 'smart', selectedKey: 'm-4' })
    const { container, unmount } = await render(<MessageReader />)

    // Initially smart inversion applied for m-4 (light rich)
    await waitFor(() => {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).toContain('filter:invert(100%)')
    })

    // Click toggle to switch to original mode
    const toggleBtn = container.querySelector('[data-ui="MR11"]')
    expect(toggleBtn).not.toBeNull()
    await click(toggleBtn!)

    // Now m-4 is in original mode (no invert)
    await waitFor(() => {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).not.toContain('filter:invert(100%)')
    })

    // Switch to m-2 (which has no override, should respect default)
    await act(async () => {
      useMailStore.setState({ selectedKey: 'm-2' })
    })

    // Switch back to m-4
    await act(async () => {
      useMailStore.setState({ selectedKey: 'm-4' })
    })

    // m-4 MUST still be in original mode (not wiped by switching to m-2)
    await waitFor(() => {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).not.toContain('filter:invert(100%)')
    })

    // Simulate navigating to Settings (unmount MessageReader) and returning
    unmount()
    const { container: remounted } = await render(<MessageReader />)

    // m-4 override still preserved from mailStore
    await waitFor(() => {
      const iframe = remounted.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).not.toContain('filter:invert(100%)')
    })

    // Assert viewModeOverrides is NOT persisted to localStorage (resets on page refresh, AC-017)
    const stored = JSON.parse(localStorage.getItem('mail-ui-storage') || '{}')
    expect(stored.state?.viewModeOverrides).toBeUndefined()
  })

  it('hides the long-term sender option when can_allow_sender is false (t066 AC-006, t0284 AC-0003)', async () => {
    useMailStore.setState({ selectedKey: 'm-5' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.querySelector('[data-ui="MR16"]')).not.toBeNull())
    await click(container.querySelector('[data-ui="MR16"]'))
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    const labels = [...document.querySelectorAll('[role=menu] [role=menuitem]')].map((node) => node.textContent)
    expect(labels).toEqual(['仅加载本封图片'])
    expect(container.textContent).not.toContain('始终允许此发件人')
  })

  it('keeps the original image state on failure, shows inline feedback and allows retry (t066 AC-013, t0284 AC-0003)', async () => {
    const originalFetch = globalThis.fetch
    let fail = true
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u === '/api/mail/messages/m-2') {
        const response = await originalFetch(url, init)
        const data = await response.json()
        return json(fail ? data : {
          ...data, remote_images_allowed: true, remote_images_message_allowed: true, remote_images_sender_allowed: false,
          remote_images: [{ url: 'https://tracker.test/pixel.png', proxy_url: '/api/mail/messages/m-2/remote-images?url=pixel&token=tok' }],
        })
      }
      if (u.endsWith('/allow-remote-images')) {
        posts.push({ url: u, body: init.body ? JSON.parse(String(init.body)) : {} })
        return fail ? json({ detail: 'Database error' }, 500) : json({ success: true, remote_images_allowed: true })
      }
      return originalFetch(url, init)
    }))

    try {
      useMailStore.setState({ selectedKey: 'm-2' })
      const { container } = await render(<MessageReader />)
      const trigger = () => container.querySelector('[data-ui="MR16"]') as HTMLButtonElement
      await waitFor(() => expect(trigger()?.getAttribute('data-image-state')).toBe('blocked'))
      await click(trigger())
      await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
      await click(document.querySelector('[role=menuitem]'))

      await waitFor(() => expect(container.querySelector('[role=alert]')?.textContent).toContain('Database error'))
      expect(trigger().getAttribute('data-image-state')).toBe('blocked')
      expect(trigger().getAttribute('title')).toBe('远程图片已拦截')
      expect(document.querySelector('[role=menu]')).toBeNull()

      fail = false
      await click(trigger())
      await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
      await click(document.querySelector('[role=menuitem]'))
      await waitFor(() => expect(trigger().getAttribute('data-image-state')).toBe('message'))
      expect(container.querySelector('[role=alert]')).toBeNull()
      expect(posts.filter((p) => p.url === '/api/mail/messages/m-2/allow-remote-images')).toHaveLength(2)
    } finally {
      vi.stubGlobal('fetch', originalFetch)
    }
  })

  it('translates a plain-text body in place and toggles back to the original (t103 AC-004, AC-005)', async () => {
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    expect(translateCalls).toHaveLength(0)
    const translateBtn = container.querySelector('[data-ui=MR14]') as HTMLButtonElement
    expect(translateBtn).not.toBeNull()
    await click(translateBtn)

    await waitFor(() => expect(translateCalls).toHaveLength(1))
    expect(translateCalls[0].url).toBe('/api/mail/messages/m-1/translate')
    expect(translateCalls[0].body.segments).toEqual(['plain body text'])
    await waitFor(() => expect(container.textContent).toContain('译文'))
    expect(container.querySelector('[data-ui=MR15]')?.textContent).toContain('简体中文')
    expect(container.textContent).not.toContain('plain body text')

    await click(container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    expect(translateCalls).toHaveLength(1)
    await click(container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(container.textContent).not.toContain('plain body text'))
    expect(translateCalls).toHaveLength(1)
  })

  it('restores a cached translation after remount and toggles without another request (t119 AC-001, AC-002)', async () => {
    useMailStore.setState({ selectedKey: 'm-1' })
    const first = await render(<MessageReader />)
    await waitFor(() => expect(first.container.textContent).toContain('plain body text'))
    await click(first.container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(first.container.textContent).toContain('译文'))
    expect(translateCalls).toHaveLength(1)
    first.unmount()

    const second = await render(<MessageReader />)
    await waitFor(() => expect(second.container.textContent).toContain('译文'))
    expect(translateCalls).toHaveLength(1)
    expect(second.container.textContent).not.toContain('plain body text')
    expect(second.container.querySelector('[data-ui=MR15]')?.textContent).toContain('简体中文')

    await click(second.container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(second.container.textContent).toContain('plain body text'))
    await click(second.container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(second.container.textContent).not.toContain('plain body text'))
    expect(translateCalls).toHaveLength(1)
  })

  it('ignores and removes a cache entry whose fingerprint does not match the body (t119 AC-003)', async () => {
    localStorage.setItem(
      TRANSLATION_CACHE_KEY,
      JSON.stringify({
        'm-1': { fingerprint: 'stale', translatedBody: '旧译文', targetLang: 'zh-CN', engine: 'server', updatedAt: Date.now() },
      }),
    )
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    expect(container.textContent).not.toContain('译文')
    await waitFor(() => {
      const map = JSON.parse(localStorage.getItem(TRANSLATION_CACHE_KEY) || '{}')
      expect(map['m-1']).toBeUndefined()
    })
    expect(translateCalls).toHaveLength(0)
  })

  it('still translates and displays when the browser cache rejects writes (t119 AC-005)', async () => {
    const original = Storage.prototype.setItem
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, key: string, value: string) {
      if (key === TRANSLATION_CACHE_KEY) throw new Error('quota exceeded')
      return original.call(this, key, value)
    })
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    await click(container.querySelector('[data-ui=MR14]')!)

    await waitFor(() => expect(container.textContent).toContain('译文'))
    expect(container.querySelector('.reader-translation-error')).toBeNull()
    expect(localStorage.getItem(TRANSLATION_CACHE_KEY)).toBeNull()
  })

  it('does not leave a message stuck in loading after switching away and back (t103 AC-005)', async () => {
    translateResponder = () => new Promise<Response>(() => {})
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    await click(container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(container.querySelector('[data-ui=MR14]')?.getAttribute('title')).toContain('翻译中'))

    await act(async () => { useMailStore.setState({ selectedKey: 'm-3' }) })
    await act(async () => { useMailStore.setState({ selectedKey: 'm-1' }) })
    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    expect(container.querySelector('[data-ui=MR14]')?.getAttribute('title')).toBe('翻译')
    expect((container.querySelector('[data-ui=MR14]') as HTMLButtonElement).disabled).toBe(false)
  })

  it('translates on-device without any request to the server when browser API is available (t103 AC-004, AC-008)', async () => {
    const translate = stubBrowserTranslator(['本机译文'])
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    await click(container.querySelector('[data-ui=MR14]')!)

    await waitFor(() => expect(translate).toHaveBeenCalledWith('plain body text'))
    await waitFor(() => expect(container.textContent).toContain('本机译文'))
    expect(translateCalls).toHaveLength(0)
    expect(container.querySelector('[data-ui=MR15]')?.textContent).toContain('译文 · 简体中文')
  })

  it('uses the server-only engine from settings and skips the browser translator (t117 AC-003)', async () => {
    translationEngine = 'server'
    const translate = stubBrowserTranslator(['本机译文'])
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    await click(container.querySelector('[data-ui=MR14]')!)

    await waitFor(() => expect(translateCalls).toHaveLength(1))
    await waitFor(() => expect(container.textContent).toContain('译文'))
    expect(translate).not.toHaveBeenCalled()
    expect(translateCalls[0].body.segments).toEqual(['plain body text'])
  })

  it('disables translation until the engine preference has loaded (t117 AC-003)', async () => {
    settingsResponder = () => new Promise<Response>(() => {})
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    const button = container.querySelector('[data-ui=MR14]') as HTMLButtonElement
    expect(button.disabled).toBe(true)
    expect(button.getAttribute('title')).toBe('翻译设置加载中')
    expect(translateCalls).toHaveLength(0)
  })

  it('refuses translation with an explicit error when the engine preference fails to load (t117 AC-004)', async () => {
    settingsResponder = () => json({ detail: 'settings unavailable' }, 500)
    const translate = stubBrowserTranslator(['本机译文'])
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    await waitFor(() => expect(container.querySelector('[data-ui=MR14]')?.getAttribute('title')).toBe('翻译设置加载失败，点击重试'))
    await click(container.querySelector('[data-ui=MR14]')!)

    await waitFor(() => expect(container.textContent).toContain('翻译设置加载失败，请重试。'))
    expect(translate).not.toHaveBeenCalled()
    expect(translateCalls).toHaveLength(0)
  })

  it('falls back to the configured server when on-device translation fails (t103 AC-004)', async () => {
    vi.stubGlobal('Translator', {
      availability: vi.fn(async () => 'available'),
      create: vi.fn(async () => ({
        translate: vi.fn(async () => { throw new Error('on-device failure') }),
        destroy: vi.fn(),
      })),
    })
    vi.stubGlobal('LanguageDetector', {
      availability: vi.fn(async () => 'available'),
      create: vi.fn(async () => ({
        detect: vi.fn(async () => [{ detectedLanguage: 'en', confidence: 0.99 }]),
        destroy: vi.fn(),
      })),
    })
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    await click(container.querySelector('[data-ui=MR14]')!)

    await waitFor(() => expect(translateCalls).toHaveLength(1))
    await waitFor(() => expect(container.textContent).toContain('译文'))
    expect(container.querySelector('[data-ui=MR15]')?.textContent).toContain('译文 · 简体中文')
  })

  it('translates HTML text nodes without touching remote image targets or introducing markup (t103 AC-006, AC-008)', async () => {
    useMailStore.setState({ selectedKey: 'm-2' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('blocked'))
    await click(container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(translateCalls).toHaveLength(1))
    expect(translateCalls[0].body.segments).toEqual(['Remote image mail'])
    expect(JSON.stringify(translateCalls[0].body)).not.toContain('https://tracker.test')

    await waitFor(() => {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).toContain('译文')
    })
    const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
    expect(iframe.srcdoc).not.toContain('<script')
    expect(iframe.srcdoc).toContain('https://tracker.test/pixel.png')
    expect(container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('blocked')
  })

  it('keeps the original readable and deduplicates repeated clicks while translating (t103 AC-004)', async () => {
    let resolveTranslate: ((response: Response) => void) | null = null
    translateResponder = () => new Promise<Response>((resolve) => { resolveTranslate = resolve })
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)

    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    const btn = container.querySelector('[data-ui=MR14]') as HTMLButtonElement
    await click(btn)
    await waitFor(() => expect(btn.getAttribute('title')).toContain('翻译中'))
    expect(container.textContent).toContain('plain body text')
    await click(btn)
    expect(translateCalls).toHaveLength(1)

    await act(async () => {
      resolveTranslate!(json({ translations: ['正文译文'], target_lang: 'zh-CN' }))
    })
    await waitFor(() => expect(container.textContent).toContain('正文译文'))
    expect(container.textContent).not.toContain('plain body text')
  })

  it('offers retry on failure and an inline notice when translation is not configured (t103 AC-007)', async () => {
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.textContent).toContain('plain body text'))

    translateResponder = () => json({ detail: 'translation failed' }, 502)
    await click(container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(container.textContent).toContain('翻译服务暂时不可用或超时，请稍后重试。'))
    expect(container.textContent).toContain('plain body text')
    expect(container.querySelector('[data-ui=MR14]')?.getAttribute('title')).toBe('重试翻译')

    translateResponder = () => json({ detail: 'translation service is not configured' }, 503)
    await click(container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => expect(container.textContent).toContain('浏览器翻译不可用，且未配置服务端翻译。'))
    expect(container.textContent).toContain('设置 → 通用 → 翻译服务')
    expect(container.textContent).toContain('浏览器是否支持内置翻译')
    expect(translateCalls).toHaveLength(2)
  })

  it('preserves image authorization and dark-mode view when toggling translation (t103 AC-007)', async () => {
    useMailStore.setState({ selectedKey: 'm-2', theme: 'light', mailBodyDarkMode: 'smart' })
    const { container } = await render(<MessageReader />)
    const trigger = () => container.querySelector('[data-ui="MR16"]') as HTMLButtonElement
    await waitFor(() => expect(trigger()?.getAttribute('data-image-state')).toBe('blocked'))
    await click(trigger())
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    await click(document.querySelector('[role=menuitem]'))
    await waitFor(() => {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).toContain('/api/mail/messages/m-2/remote-images')
      expect(trigger().getAttribute('data-image-state')).toBe('message')
    })

    await click(container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).toContain('/api/mail/messages/m-2/remote-images')
    })
    expect(trigger().getAttribute('data-image-state')).toBe('message')
    expect(trigger().getAttribute('title')).toBe('已允许本封图片')
    await click(container.querySelector('[data-ui=MR14]')!)
    await waitFor(() => {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement
      expect(iframe.srcdoc).toContain('/api/mail/messages/m-2/remote-images')
    })
    expect(trigger().getAttribute('data-image-state')).toBe('message')
  })

  it('discards a late translation response after switching messages (t103 AC-005)', async () => {
    let resolveTranslate: ((response: Response) => void) | null = null
    translateResponder = () => new Promise<Response>((resolve) => { resolveTranslate = resolve })
    useMailStore.setState({ selectedKey: 'm-1' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.textContent).toContain('plain body text'))
    await click(container.querySelector('[data-ui=MR14]')!)

    await act(async () => {
      useMailStore.setState({ selectedKey: 'm-3' })
    })
    await waitFor(() => {
      const iframe = container.querySelector('iframe.email-body-frame') as HTMLIFrameElement | null
      expect(iframe?.srcdoc).toContain('Another remote image')
    })
    await act(async () => {
      resolveTranslate!(json({ translations: ['stale translation'], target_lang: 'zh-CN' }))
    })
    await waitFor(() => expect(translateCalls).toHaveLength(1))
    expect(container.textContent).not.toContain('stale translation')
  })

  it('t116 AC-003: renders concise unselected-mail and body-sync placeholders without background worker prose (#43, #45)', async () => {
    const bannedWorkerCopy = [
      '从邮件列表中选择一封邮件以查看内容。',
      '任务提交后由后台归档 Worker 拉取完整原文。',
      '后台未能完成正文归档，可重新提交任务。',
      '释放存储空间后，后台任务会继续处理。',
      '后台归档 Worker 将拉取并保存完整原文。',
      '该邮件目前仅同步了元数据摘要。后台归档任务将自动排队拉取完整原文。',
    ]

    // #43: unselected state
    useMailStore.setState({ selectedKey: null })
    const { container } = await render(<MessageReader />)
    expect(container.querySelector('[data-ui="MR10"]')?.textContent).toBe('未选择邮件')
    expect(container.textContent).not.toContain('从邮件列表中选择一封邮件以查看内容。')

    // #45: archive states (submitting, queued, failed, quota-paused)
    let currentState: { archive_state?: string; archive_has_error?: boolean } = { archive_state: 'archive_pending', archive_has_error: false }
    let hangSyncPost = true
    const originalFetch = globalThis.fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = String(url)
      if (u.endsWith('/sync-body') && init.method === 'POST') {
        if (hangSyncPost) return new Promise<Response>(() => {})
        return json({ message_id: 'm-unarchived', job_id: 'j-1', status: 'queued' }, 202)
      }
      if (u === '/api/mail/messages/m-unarchived') {
        return json({
          id: 'm-unarchived', account_id: 'acc-1', subject: 'Unarchived Email', from_address: 'u@x.test', from_name: 'Unarchived',
          from: 'Unarchived <u@x.test>', to: 'box@x.test', cc: '', date: '2018-10-26T12:00:00Z', is_read: false,
          is_flagged: false, has_attachments: false, snippet: 'Snippet', body: '', body_type: 'empty',
          parse_error: null, is_archived: false, ...currentState, attachments: [],
        })
      }
      return originalFetch(url, init)
    }))

    await act(async () => { useMailStore.setState({ selectedKey: 'm-unarchived' }) })
    await waitFor(() => expect(container.textContent).toContain('正在提交正文同步任务…'))
    for (const text of bannedWorkerCopy) expect(container.textContent).not.toContain(text)

    hangSyncPost = false
    currentState = { archive_state: 'archive_in_progress', archive_has_error: false }
    await act(async () => {
      useMailStore.setState({ selectedKey: 'm-1' })
    })
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', 'm-unarchived'] })
      useMailStore.setState({ selectedKey: 'm-unarchived' })
    })
    await waitFor(() => expect(container.textContent).toContain('后台正在同步邮件正文…'))
    for (const text of bannedWorkerCopy) expect(container.textContent).not.toContain(text)

    currentState = { archive_state: 'archive_failed', archive_has_error: true }
    await act(async () => { await queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', 'm-unarchived'] }) })
    await waitFor(() => expect(container.textContent).toContain('正文同步失败'))
    expect(container.textContent).toContain('立即重试同步')
    for (const text of bannedWorkerCopy) expect(container.textContent).not.toContain(text)

    currentState = { archive_state: 'archive_paused_quota', archive_has_error: false }
    await act(async () => { await queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', 'm-unarchived'] }) })
    await waitFor(() => expect(container.textContent).toContain('正文同步因存储配额暂停'))
    for (const text of bannedWorkerCopy) expect(container.textContent).not.toContain(text)
  })
})

it('opens an authenticated deep link outside the initial page without changing the inbox', async () => {
  const { MailTarget } = await import('./message_tools')
  const id = '17263510-8509-4301-902f-30011b03bdaa'
  const previous = globalThis.fetch
  const data = {id, account_id:'other', account_email:'other@example.org', subject:'deep link subject',
    from_address:'sender@example.org', from:'sender@example.org', is_read:false, to:[], cc:[], attachments:[]}
  vi.stubGlobal('fetch', (url:string, init:RequestInit) => {
    if (url.endsWith(id + '/locate')) return json(data)
    if (url.endsWith(id)) return json({...data, body_type:'text', body:'offscreen message body', is_archived:true})
    return previous(url,init)
  })
  const inbox = queryClient.getQueryData<MailItem[]>(queryKeys.inbox(ALL_ACCOUNTS))!
  expect(inbox.some(m => m.id === id)).toBe(false)
  window.history.replaceState(null,'','/#message=' + id)
  const { container } = await render(<><MailTarget /><MessageReader /></>)
  await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('offscreen message body'))
  expect(container.querySelector('.reader-recipient-account')?.textContent).toContain('other@example.org')
  expect(queryClient.getQueryData(queryKeys.inbox(ALL_ACCOUNTS))).toBe(inbox)
})


it.each(['confirmed@example.org','box@x.test', null])('shows only confirmed distinct delivery alias %s even when history fails', async alias => {
  const original=globalThis.fetch
  vi.stubGlobal('fetch',async (url:string,init:RequestInit)=>{
    if(url.endsWith('?action=conversation')) return json({},503)
    const response=await original(url,init)
    return url==='/api/mail/messages/m-1'?json({...await response.json(),recipient_alias:alias}):response
  })
  useMailStore.setState({selectedKey:'m-1',threadEnabled:true})
  const {container}=await render(<MessageReader/>)
  await waitFor(()=>expect(container.textContent).toContain('会话读取失败'))
  expect(container.textContent).toContain('plain body text')
  expect(container.querySelector('[aria-label="查看会话"], [aria-label="单封模式"]')).toBeNull()
  expect(container.textContent?.includes('收件别名')).toBe(alias==='confirmed@example.org')
  if (alias === 'confirmed@example.org') {
    expect(container.querySelector('.reader-alias-line button[aria-label="复制邮箱地址 confirmed@example.org"]')).not.toBeNull()
  }
})
