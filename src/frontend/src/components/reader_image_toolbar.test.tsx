// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import MessageReader from './MessageReader'
import { useMailStore } from '../store/mailStore'
import { __resetCsrfForTests } from '../api/client'
import { ALL_ACCOUNTS, queryClient, queryKeys, type MailItem } from '../api/queries'
import { cleanup, click, render, waitFor } from '../test/render'

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function item(id: string, overrides: Partial<MailItem> = {}): MailItem {
  return {
    id, subject: `Subject ${id}`, from: 'Sender <sender@x.test>', is_read: true, is_flagged: false,
    has_attachments: false, accountEmail: 'box@x.test', accountId: 'acc-1', folder: 'inbox', ...overrides,
  }
}

function detail(id: string, overrides: Record<string, unknown> = {}) {
  return {
    id, account_id: 'acc-1', subject: `Subject ${id}`, from_address: 'sender@x.test', from_name: 'Sender',
    from: 'Sender <sender@x.test>', to: 'box@x.test', to_addresses: [{ name: null, address: 'box@x.test' }],
    cc: '', cc_addresses: [], date: '2026-10-20T08:00:00Z', is_read: true, is_flagged: false,
    has_attachments: false, snippet: null, body: `body current ${id}`, body_type: 'text', parse_error: null,
    is_archived: true, archive_state: 'archive_complete', archive_has_error: false,
    remote_images_allowed: false, remote_images_message_allowed: false, remote_images_sender_allowed: false,
    can_allow_sender: true, remote_images: [], attachments: [], ...overrides,
  }
}

type ConversationHandler = unknown[] | (() => Response | Promise<Response>)

function installFetch({
  details,
  conversations = {},
  onAllow,
  onPost,
}: {
  details: Record<string, Record<string, unknown>>
  conversations?: Record<string, ConversationHandler>
  onAllow?: (url: string, init: RequestInit) => Response | Promise<Response> | undefined
  onPost?: (url: string, init: RequestInit) => Response | undefined
}) {
  const calls: string[] = []
  const fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const u = String(url)
    calls.push(u)
    if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
    if (u === '/api/settings') return json({ settings: { translation_engine: 'auto' }, translation_api_key_configured: false })
    if (u.startsWith('/api/accounts')) return json({ accounts: [], total: 0, limit: 200, offset: 0, has_more: false })
    if (u === '/api/mail/translation/limits') return json({ max_segments: 500, max_chars: 20000, timeout_s: 30 })
    const conversation = u.match(/\/api\/outgoing\/original\/([^?]+)\?action=conversation$/)
    if (conversation) {
      const entry = conversations[decodeURIComponent(conversation[1])]
      if (typeof entry === 'function') return entry()
      return json(entry ?? [])
    }
    const detailMatch = u.match(/^\/api\/mail\/messages\/([^/?]+)$/)
    if (detailMatch && init.method !== 'POST') {
      const target = details[decodeURIComponent(detailMatch[1])]
      return target ? json(target) : json({ detail: 'not found' }, 404)
    }
    if (u.endsWith('/allow-remote-images') && init.method === 'POST') {
      const custom = onAllow?.(u, init)
      if (custom) return custom
      return json({ success: true, remote_images_allowed: true })
    }
    if (init.method === 'POST') {
      const custom = onPost?.(u, init)
      if (custom) return custom
      return json({ id: 'm', account_id: 'acc-1', operation_id: 'op', is_flagged: true, success: true })
    }
    return json({ detail: `unexpected ${u}` }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { calls, fetchMock }
}

beforeEach(() => {
  useMailStore.setState({ selectedKey: null, theme: 'light', threadEnabled: true, mobileView: 'detail' })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  __resetCsrfForTests()
})

describe('t0284 reader image toolbar and conversation visibility', () => {
  it('AC-0001: hides the image button for plain text and inline-only mail, without a body banner', async () => {
    const list = [item('m-text'), item('m-inline')]
    const details: Record<string, Record<string, unknown>> = {
      'm-text': detail('m-text', { body: 'plain body', body_type: 'text' }),
      'm-inline': detail('m-inline', {
        body: '<p>inline only</p><img src="cid:logo">', body_type: 'html',
        attachments: [{ id: 'att-inline', name: 'logo.png', size: 10, contentType: 'image/png', is_inline: true, content_id: 'logo', preview_url: '/api/mail/attachments/att-inline/preview?token=t' }],
      }),
    }
    installFetch({ details })
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), list)
    useMailStore.setState({ selectedKey: 'm-text' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('plain body'))
    expect(container.querySelector('[data-ui="MR16"]')).toBeNull()
    expect(container.querySelector('.remote-image-notice')).toBeNull()

    act(() => useMailStore.setState({ selectedKey: 'm-inline' }))
    await waitFor(() => expect(container.querySelector('iframe.email-body-frame')?.getAttribute('srcdoc')).toContain('inline only'))
    expect(container.querySelector('[data-ui="MR16"]')).toBeNull()
    expect(container.querySelector('.remote-image-notice')).toBeNull()
    expect(container.textContent).not.toContain('远程图片已拦截')
  })

  it('AC-0002/AC-0004: derives the icon from server authorization basis on refresh and revoke', async () => {
    const remoteDetail = detail('m-remote', {
      body: '<p>away</p><img src="https://tracker.test/p.png">', body_type: 'html',
      remote_images_allowed: true, remote_images_message_allowed: true, remote_images_sender_allowed: true,
      remote_images: [{ url: 'https://tracker.test/p.png', proxy_url: '/api/mail/messages/m-remote/remote-images?url=x&token=t' }],
    })
    const details = { 'm-remote': remoteDetail }
    const { calls } = installFetch({ details })
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [item('m-remote')])
    useMailStore.setState({ selectedKey: 'm-remote' })
    const first = await render(<MessageReader />)
    await waitFor(() => expect(first.container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('sender'))
    expect(first.container.querySelector('[data-ui="MR16"]')?.getAttribute('title')).toBe('已允许此发件人的图片')
    expect(first.container.querySelector('[data-ui="MR16"] svg')?.classList.contains('lucide-images')).toBe(true)
    expect(first.container.querySelector('iframe.email-body-frame')?.getAttribute('srcdoc')).toContain('/api/mail/messages/m-remote/remote-images')
    first.unmount()
    queryClient.removeQueries({ queryKey: ['detail', 'mail-core', 'm-remote'] })

    // Sender revoked: server detail now reports only message-level authorization.
    remoteDetail.remote_images_sender_allowed = false
    const second = await render(<MessageReader />)
    await waitFor(() => expect(second.container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('message'))
    expect(second.container.querySelector('[data-ui="MR16"]')?.getAttribute('title')).toBe('已允许本封图片')
    expect(second.container.querySelector('[data-ui="MR16"] svg')?.classList.contains('lucide-image')).toBe(true)
    second.unmount()
    queryClient.removeQueries({ queryKey: ['detail', 'mail-core', 'm-remote'] })

    // Sender-only authorization also shows the stacked-image state; blocked shows ImageOff.
    remoteDetail.remote_images_message_allowed = false
    remoteDetail.remote_images_sender_allowed = true
    const third = await render(<MessageReader />)
    await waitFor(() => expect(third.container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('sender'))
    third.unmount()
    queryClient.removeQueries({ queryKey: ['detail', 'mail-core', 'm-remote'] })
    remoteDetail.remote_images_allowed = false
    remoteDetail.remote_images_sender_allowed = false
    remoteDetail.remote_images = []
    const fourth = await render(<MessageReader />)
    await waitFor(() => expect(fourth.container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('blocked'))
    expect(fourth.container.querySelector('[data-ui="MR16"] svg')?.classList.contains('lucide-image-off')).toBe(true)
    expect(calls.filter((u) => u === '/api/mail/messages/m-remote').length).toBeGreaterThanOrEqual(4)
  })

  it('AC-0003: blocks duplicate authorization while pending and isolates a late failure from another mail', async () => {
    let release!: (response: Response) => void
    const pending = new Promise<Response>((resolve) => { release = resolve })
    let allowCalls = 0
    const details = {
      'm-a': detail('m-a', { body: '<p>a</p><img src="https://tracker.test/a.png">', body_type: 'html' }),
      'm-b': detail('m-b', { body: '<p>b</p><img src="https://tracker.test/b.png">', body_type: 'html' }),
    }
    installFetch({
      details,
      onAllow: (url) => {
        if (url.includes('/messages/m-a/')) {
          allowCalls += 1
          return pending
        }
        return json({ success: true, remote_images_allowed: true })
      },
    })
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [item('m-a'), item('m-b')])
    useMailStore.setState({ selectedKey: 'm-a' })
    const { container } = await render(<MessageReader />)
    const trigger = () => container.querySelector('[data-ui="MR16"]') as HTMLButtonElement
    await waitFor(() => expect(trigger()?.getAttribute('data-image-state')).toBe('blocked'))
    await click(trigger())
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    await click(document.querySelector('[role=menuitem]'))
    await waitFor(() => expect(trigger().getAttribute('aria-busy')).toBe('true'))
    expect(allowCalls).toBe(1)

    await click(trigger())
    await waitFor(() => expect(document.querySelector('[role=menu]')).not.toBeNull())
    const pendingItem = document.querySelector('[role=menuitem]') as HTMLButtonElement
    expect(pendingItem.disabled).toBe(true)
    await click(pendingItem)
    expect(allowCalls).toBe(1)

    act(() => useMailStore.setState({ selectedKey: 'm-b' }))
    await waitFor(() => expect(container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('blocked'))
    await act(async () => { release(json({ detail: 'late failure' }, 500)) })
    await waitFor(() => expect(container.querySelector('iframe.email-body-frame')?.getAttribute('srcdoc')).toContain('b'))
    expect(container.querySelector('[role=alert]')).toBeNull()
    expect(container.querySelector('[data-ui="MR16"]')?.getAttribute('data-image-state')).toBe('blocked')
    expect(container.textContent).not.toContain('late failure')
    expect(useMailStore.getState().selectedKey).toBe('m-b')
  })

  it('AC-0005/AC-0006: conversation toggle requires confirmed history and restores after independent mail', async () => {
    const conversations: Record<string, ConversationHandler> = {
      'm-c1': [
        { id: 'm-c0', sender: 'old1@x.test', date: '2026-10-19T08:00:00Z', subject: 'Old one', text: 'history one', codes: [] },
        { id: 'm-c1', sender: 'sender@x.test', date: '2026-10-20T08:00:00Z', subject: 'Subject m-c1', text: 'current duplicate', codes: [] },
      ],
      'm-ind': [],
      'm-c2': [{ id: 'm-c0b', sender: 'old2@x.test', date: '2026-10-18T08:00:00Z', subject: 'Old two', text: 'history two', codes: [] }],
    }
    const details = {
      'm-c1': detail('m-c1', { from_address: 'news@x.test', body: 'body current m-c1' }),
      'm-ind': detail('m-ind', { from_address: 'news@x.test', body: 'body current m-ind' }),
      'm-c2': detail('m-c2', { from_address: 'news@x.test', body: 'body current m-c2' }),
    }
    const posts: string[] = []
    installFetch({ details, conversations, onPost: (url) => { posts.push(url); return undefined } })
    const list = [item('m-c1'), item('m-ind'), item('m-c2')]
    const order = list.map((entry) => entry.id)
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), list)
    useMailStore.setState({ selectedKey: 'm-c1', threadEnabled: true })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[aria-label="单封模式"]')?.getAttribute('aria-pressed')).toBe('true'))
    await waitFor(() => expect(container.querySelector('[aria-label="邮件会话"]')?.textContent).toContain('history one'))
    expect(container.querySelectorAll('[aria-label="邮件会话"] details')).toHaveLength(1)
    expect(container.querySelector('[aria-label="邮件会话"]')?.textContent).not.toContain('current duplicate')
    expect(container.querySelector('.email-body-text')?.textContent).toBe('body current m-c1')

    await click(container.querySelector('[aria-label="单封模式"]'))
    expect(container.querySelector('[aria-label="邮件会话"]')).toBeNull()
    await waitFor(() => expect(container.querySelector('[aria-label="查看会话"]')?.getAttribute('aria-pressed')).toBe('false'))

    act(() => useMailStore.setState({ selectedKey: 'm-ind' }))
    await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('body current m-ind'))
    expect(container.querySelector('[aria-label="单封模式"], [aria-label="查看会话"]')).toBeNull()
    expect(container.querySelector('[aria-label="邮件会话"]')).toBeNull()

    act(() => useMailStore.setState({ selectedKey: 'm-c2' }))
    await waitFor(() => expect(container.querySelector('[aria-label="查看会话"]')).not.toBeNull())
    expect(container.querySelector('[aria-label="邮件会话"]')).toBeNull()
    await click(container.querySelector('[aria-label="查看会话"]'))
    await waitFor(() => expect(container.querySelector('[aria-label="邮件会话"]')?.textContent).toContain('history two'))
    expect(container.querySelector('[aria-label="单封模式"]')?.getAttribute('aria-pressed')).toBe('true')
    expect(useMailStore.getState().selectedKey).toBe('m-c2')

    await click(container.querySelector('[aria-label="标记邮件"]'))
    await waitFor(() => expect(posts).toContain('/api/mail/messages/m-c2/flag'))
    expect(useMailStore.getState().selectedKey).toBe('m-c2')
    expect((queryClient.getQueryData<MailItem[]>(queryKeys.inbox(ALL_ACCOUNTS)) ?? []).map((entry) => entry.id)).toEqual(order)
  })

  it('AC-0005: hides the toggle for empty, only-current, pending and stale results; failures keep the original', async () => {
    let releaseSlow!: (response: Response) => void
    let releaseFast!: (response: Response) => void
    let slowStarted = false
    let slowPayload: unknown[] | null = null
    let fastStarted = false
    const conversations: Record<string, ConversationHandler> = {
      'm-only': [{ id: 'm-only', sender: 'sender@x.test', date: null, subject: 'Subject m-only', text: 'current', codes: [] }],
      'm-error': () => json({ detail: 'conversation unavailable' }, 503),
      'm-slow': () => {
        if (slowPayload) return json(slowPayload)
        if (!slowStarted) {
          slowStarted = true
          return new Promise<Response>((resolve) => {
            releaseSlow = (response) => resolve(response)
          })
        }
        return new Promise<Response>(() => {})
      },
      'm-fast': () => {
        if (!fastStarted) {
          fastStarted = true
          return new Promise<Response>((resolve) => { releaseFast = resolve })
        }
        return json([])
      },
    }
    const details = {
      'm-only': detail('m-only', { body: 'only current body' }),
      'm-error': detail('m-error', { body: 'original body survives' }),
      'm-slow': detail('m-slow', { body: 'slow body' }),
      'm-fast': detail('m-fast', { body: 'fast body' }),
    }
    installFetch({ details, conversations })
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [item('m-only'), item('m-error'), item('m-slow'), item('m-fast')])
    useMailStore.setState({ selectedKey: 'm-only' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('only current body'))
    expect(container.querySelector('[aria-label="单封模式"], [aria-label="查看会话"]')).toBeNull()
    expect(container.querySelector('[aria-label="邮件会话"]')).toBeNull()

    act(() => useMailStore.setState({ selectedKey: 'm-error' }))
    await waitFor(() => expect(container.querySelector('[role=alert]')?.textContent).toBe('会话读取失败'))
    expect(container.querySelector('.email-body-text')?.textContent).toBe('original body survives')
    expect(container.querySelector('[aria-label="单封模式"], [aria-label="查看会话"]')).toBeNull()

    act(() => useMailStore.setState({ selectedKey: 'm-slow' }))
    await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('slow body'))
    expect(container.querySelector('[aria-label="单封模式"], [aria-label="查看会话"]')).toBeNull()
    act(() => useMailStore.setState({ selectedKey: 'm-fast' }))
    await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('fast body'))
    expect(container.querySelector('[aria-label="单封模式"], [aria-label="查看会话"]')).toBeNull()
    slowPayload = [{ id: 'old', sender: 'x@x.test', date: null, subject: 'stale history', text: 'stale history text', codes: [] }]
    await act(async () => {
      releaseSlow!(json(slowPayload))
    })
    await waitFor(() => expect(container.querySelector('.email-body-text')?.textContent).toBe('fast body'))
    expect(container.querySelector('[aria-label="邮件会话"]')).toBeNull()
    expect(container.textContent).not.toContain('stale history text')
    expect(container.querySelector('[aria-label="单封模式"], [aria-label="查看会话"]')).toBeNull()
    await act(async () => {
      releaseFast!(json([{ id: 'fresh', sender: 'y@y.test', date: null, subject: 'fresh history', text: 'fresh history text', codes: [] }]))
    })
    await waitFor(() => expect(container.querySelector('[aria-label="单封模式"]')).not.toBeNull())
    expect(container.querySelector('[aria-label="邮件会话"]')?.textContent).toContain('fresh history text')
    act(() => useMailStore.setState({ selectedKey: 'm-slow' }))
    await waitFor(() => expect(container.querySelector('[aria-label="邮件会话"]')?.textContent).toContain('stale history text'))
  })

  it('AC-0007/AC-0008: cleans the header, labels the owning account near recipients and keeps address copy', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    const details = {
      'm-head': detail('m-head', {
        to: 'Alias <alias@example.test>',
        to_addresses: [{ name: 'Alias', address: 'alias@example.test' }],
        cc: 'Copy <copy@example.test>',
        cc_addresses: [{ name: 'Copy', address: 'copy@example.test' }],
        recipient_alias: 'trusted@example.test',
      }),
    }
    installFetch({ details })
    queryClient.setQueryData(queryKeys.inbox(ALL_ACCOUNTS), [item('m-head', { accountEmail: 'box@x.test' })])
    useMailStore.setState({ selectedKey: 'm-head' })
    const { container } = await render(<MessageReader />)
    await waitFor(() => expect(container.querySelector('[data-ui="MR07"]')?.textContent).toContain('alias@example.test'))
    expect(container.textContent).not.toContain('账户信息')
    expect(container.querySelector('details.reader-account')).toBeNull()
    expect(container.querySelector('[aria-label="发件人菜单"]')).toBeNull()
    expect(container.textContent).not.toContain('查看该地址的来信')
    expect(container.querySelector('.reader-recipient-account')?.textContent).toBe('收件账号：box@x.test')
    expect(container.querySelector('.reader-sender-address')?.textContent).toContain('sender@x.test')
    expect(container.querySelector('.reader-alias-line')?.textContent).toContain('trusted@example.test')
    expect([...container.querySelectorAll('.reader-address-line')].some((node) => node.textContent?.includes('copy@example.test'))).toBe(true)
    for (const address of ['box@x.test', 'sender@x.test', 'alias@example.test', 'copy@example.test', 'trusted@example.test']) {
      expect(container.querySelector(`button[aria-label="复制邮箱地址 ${address}"]`)).not.toBeNull()
    }
    await click(container.querySelector('button[aria-label="复制邮箱地址 box@x.test"]'))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('box@x.test'))
  })
})
