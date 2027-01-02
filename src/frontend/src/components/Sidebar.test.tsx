// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Sidebar from './Sidebar'
import { buildSidebarMemberships, isSidebarLayoutReady } from '../lib/sidebar_layout'
import { useMailStore } from '../store/mailStore'
import { configurePreferenceSync, resetPreferenceSync } from '../store/preferences'
import { queryClient, queryKeys, setReadOptimistic } from '../api/queries'
import { __resetCsrfForTests, type AccountSummary } from '../api/client'
import { createThrottledInvalidator } from '../hooks/useMailCoreRealtime'
import { cleanup, render, waitFor, click, typeInto } from '../test/render'

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

const groups = [
  { id: 'group-1', name: '税务归档', color: null, account_count: 1, sort_order: 0 },
  { id: 'group-2', name: '归档项目', color: null, account_count: 0, sort_order: 1 },
]
const accounts = [
  { id: 'acc-1', email: 'finance@z.example', status: 'active', account_type: 'imap', provider: 'imap', group_id: 'group-1', group_name: '税务归档' },
  { id: 'acc-2', email: 'notes@a.example', status: 'active', account_type: 'imap', provider: 'imap', group_id: null },
]

function mockApi(options: { foldersAcc1?: any[]; failAccounts?: boolean; failStats?: boolean; partialStats?: boolean; failAcc1Stats?: boolean; failAcc2Stats?: boolean; missingInboxAcc1?: boolean; duplicateInboxFoldersAcc1?: boolean; nonSelectableParentAcc1?: boolean; emptyFoldersAcc1?: boolean; accountHealthAcc1?: { credential_state?: string; connectivity_state?: string; sync_activity?: string; last_connectivity_error?: string | null }; disabledAcc1?: boolean; disabledAcc2?: boolean; displayNameAcc1?: string; additionalAccounts?: Array<{ id: string; email: string; group_id: string | null; display_name?: string; recipient_addresses?: string[] }>; failLayout?: boolean; staleLayout?: boolean; renameResponse?: () => Promise<Response>; healthRef?: { current: { credential_state?: string; connectivity_state?: string; sync_activity?: string; last_connectivity_error?: string | null } } } = {}) {
  const calls: Array<{ url: string; method: string; body?: string }> = []
  let acc1Unread = 2
  let acc2Unread = 1
  const initialAccounts: Array<{
    id: string
    email: string
    status: string
    account_type: string
    provider: string
    group_id: string | null
    group_name?: string
    display_name?: string
    recipient_addresses?: string[]
  }> = [
    ...accounts.map((account) => ({ ...account, group_id: account.group_id ?? null })),
    ...(options.additionalAccounts || []).map((account) => ({
      id: account.id,
      email: account.email,
      status: 'active',
      account_type: 'imap',
      provider: 'imap',
      group_id: account.group_id,
      group_name: account.group_id === 'group-2' ? '归档项目' : undefined,
      display_name: account.display_name,
      recipient_addresses: account.recipient_addresses,
    })),
  ]
  const health = options.healthRef?.current ?? options.accountHealthAcc1
  let currentAccounts: Array<{
    id: string
    email: string
    status: string
    credential_state: string
    connectivity_state: string
    sync_activity: string
    last_connectivity_error: string | null
    account_type: string
    provider: string
    group_id: string | null
    group_name?: string
    display_name?: string
    sync_enabled?: boolean
    recipient_addresses?: string[]
  }> = initialAccounts.map((account) => ({
    ...account,
    group_id: account.group_id ?? null,
    display_name: account.id === 'acc-1' ? options.displayNameAcc1 : account.display_name,
    sync_enabled: account.id === 'acc-1' ? !options.disabledAcc1 : !options.disabledAcc2,
    credential_state: account.id === 'acc-1' ? health?.credential_state ?? 'valid' : 'valid',
    connectivity_state: account.id === 'acc-1' ? health?.connectivity_state ?? 'connected' : 'connected',
    sync_activity: account.id === 'acc-1' ? health?.sync_activity ?? 'idle' : 'idle',
    last_connectivity_error: account.id === 'acc-1' ? health?.last_connectivity_error ?? null : null,
    recipient_addresses: account.recipient_addresses,
  }))
  let currentGroups = groups.map((group) => ({ ...group }))
  let revision = 0
  let currentLayout: {
    revision: string
    group_ids: string[]
    master_account_ids: string[]
    ungrouped_account_ids: string[]
    group_account_ids: Record<string, string[]>
  } = {
    revision: String(revision).padStart(64, '0'),
    group_ids: groups.map((group) => group.id),
    master_account_ids: ['acc-2', 'acc-1', ...((options.additionalAccounts || []).map((account) => account.id))],
    ungrouped_account_ids: ['acc-2', ...((options.additionalAccounts || []).filter((account) => !account.group_id).map((account) => account.id))],
    group_account_ids: {
      'group-1': ['acc-1'],
      'group-2': (options.additionalAccounts || []).filter((account) => account.group_id === 'group-2').map((account) => account.id),
    },
  }
  vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    const method = init?.method || 'GET'
    calls.push({ url: url.pathname + url.search, method, body: typeof init?.body === 'string' ? init.body : undefined })
    if (url.pathname === '/api/auth/me') return json({ csrf_token: 'test-csrf' })
    if (url.pathname === '/api/sidebar/layout' && method === 'GET') return json(currentLayout)
    if (url.pathname === '/api/groups' && method === 'GET') return json({ groups: currentGroups })
    if (url.pathname.startsWith('/api/groups/') && method === 'PATCH') {
      if (options.renameResponse) return options.renameResponse()
      const id = url.pathname.split('/').at(-1)!
      const name = JSON.parse(String(init?.body)).name as string
      currentGroups = currentGroups.map((group) => group.id === id ? { ...group, name } : group)
      currentAccounts = currentAccounts.map((account) => account.group_id === id ? { ...account, group_name: name } : account)
      revision += 1
      currentLayout = { ...currentLayout, revision: String(revision).padStart(64, '0') }
      return json({ id, name, color: null, account_count: 1, sort_order: 0 })
    }
    if (url.pathname.startsWith('/api/groups/') && method === 'DELETE') {
      const id = url.pathname.split('/').at(-1)!
      currentGroups = currentGroups.filter((group) => group.id !== id)
      currentAccounts = currentAccounts.map((account) => account.group_id === id ? { ...account, group_id: null, group_name: undefined } : account)
      currentLayout = {
        ...currentLayout,
        group_ids: currentLayout.group_ids.filter((groupId) => groupId !== id),
        ungrouped_account_ids: currentLayout.master_account_ids.filter((accountId) => !currentAccounts.find((account) => account.id === accountId)?.group_id),
        group_account_ids: Object.fromEntries(Object.entries(currentLayout.group_account_ids).filter(([groupId]) => groupId !== id)),
      }
      revision += 1
      currentLayout = { ...currentLayout, revision: String(revision).padStart(64, '0') }
      return new Response(null, { status: 204 })
    }
    if (url.pathname === '/api/groups' && method === 'POST') {
      const newGroup = { id: 'group-new', name: JSON.parse(String(init?.body)).name as string, color: null, account_count: 0, sort_order: currentGroups.length }
      currentGroups = [...currentGroups, newGroup]
      currentLayout = {
        ...currentLayout,
        group_ids: [...currentLayout.group_ids, newGroup.id],
        group_account_ids: { ...currentLayout.group_account_ids, [newGroup.id]: [] },
      }
      revision += 1
      currentLayout = { ...currentLayout, revision: String(revision).padStart(64, '0') }
      return json(newGroup)
    }
    if (url.pathname === '/api/accounts') {
      if (options.failAccounts) return json({ detail: 'DB connection failed' }, 500)
      const liveHealth = options.healthRef?.current ?? options.accountHealthAcc1
      const byId = new Map(currentAccounts.map((account) => [
        account.id,
        account.id === 'acc-1' && liveHealth
          ? {
              ...account,
              credential_state: liveHealth.credential_state ?? 'valid',
              connectivity_state: liveHealth.connectivity_state ?? 'connected',
              sync_activity: liveHealth.sync_activity ?? 'idle',
              last_connectivity_error: liveHealth.last_connectivity_error ?? null,
            }
          : account,
      ]))
      const orderedAccounts = currentLayout.master_account_ids.map((id) => byId.get(id)).filter((account) => account !== undefined)
      return json({ accounts: orderedAccounts, total: orderedAccounts.length, limit: 200, offset: 0, has_more: false })
    }
    if (url.pathname === '/api/mail/stats') {
      if (options.failStats) return json({ detail: 'stats unavailable' }, 500)
      if (options.disabledAcc1 && options.disabledAcc2) return json({ total_unread: 0, accounts: [] })
      if (options.disabledAcc1) return json({ total_unread: 1, accounts: [
        { account_id: 'acc-2', unread_count: acc2Unread, total_count: 4 },
      ] })
      if (options.partialStats) return json({ total_unread: acc2Unread, accounts: [{ account_id: 'acc-2', unread_count: acc2Unread, total_count: 4 }] })
      return json({ total_unread: acc1Unread + acc2Unread, accounts: [
      { account_id: 'acc-1', unread_count: acc1Unread, total_count: 9 },
      { account_id: 'acc-2', unread_count: acc2Unread, total_count: 4 },
    ] })
    }
    if (url.pathname.startsWith('/api/mail/messages/') && url.pathname.endsWith('/read') && method === 'POST') {
      const messageId = url.pathname.split('/').at(-2) || ''
      if (messageId === 'read-acc1') acc1Unread = Math.max(0, acc1Unread - 1)
      return json({ id: messageId, is_read: true })
    }
    if (url.pathname === '/api/mail/accounts/acc-1/folder-stats') {
      if (options.foldersAcc1) return json({ account_id: 'acc-1', folders: options.foldersAcc1 })
      if (options.failAcc1Stats) return json({ detail: 'folder stats unavailable' }, 500)
      if (options.emptyFoldersAcc1) return json({ account_id: 'acc-1', folders: [] })
      if (options.duplicateInboxFoldersAcc1) return json({ account_id: 'acc-1', folders: [
        { folder_id: 'inbox-1', remote_id: 'INBOX', name: 'INBOX', role: 'inbox', kind: 'container', selectable: true, unread_count: 2, total_count: 9, parent_remote_id: null },
        { folder_id: 'inbox-alias', remote_id: '收件箱', name: '收件箱', role: 'inbox', kind: 'container', selectable: true, unread_count: 0, total_count: 0, parent_remote_id: null },
      ] })
      if (options.nonSelectableParentAcc1) return json({ account_id: 'acc-1', folders: [
        { folder_id: 'other-parent', remote_id: 'Other', name: '其他文件夹', role: 'other', kind: 'container', selectable: false, unread_count: null, total_count: null, parent_remote_id: null },
        { folder_id: 'qq-subscription', remote_id: 'Other/QQ邮件订阅', name: 'QQ邮件订阅', role: 'other', kind: 'container', selectable: true, unread_count: 0, total_count: 0, parent_remote_id: 'Other' },
      ] })
      if (options.missingInboxAcc1) return json({ account_id: 'acc-1', folders: [
        { folder_id: 'sent-1', remote_id: 'Sent', name: 'Sent', role: 'sent', kind: 'container', selectable: true, unread_count: 4, total_count: 8 },
        { folder_id: 'other-1', remote_id: 'Other', name: 'Other', role: 'other', kind: 'container', selectable: true, unread_count: 6, total_count: 10 },
      ] })
      return json({ account_id: 'acc-1', folders: [
      { folder_id: 'inbox-1', remote_id: 'INBOX', name: 'INBOX', role: 'inbox', kind: 'container', selectable: true, unread_count: 2, total_count: 9, parent_remote_id: null },
      { folder_id: 'drafts-1', remote_id: 'Drafts', name: 'Drafts', role: 'drafts', kind: 'container', selectable: true, unread_count: 0, total_count: 1, parent_remote_id: null },
      { folder_id: 'work-child', remote_id: 'Work/Invoices', name: 'Invoices', role: 'other', kind: 'container', selectable: true, unread_count: 0, total_count: 3, parent_remote_id: 'Work' },
      { folder_id: 'work', remote_id: 'Work', name: 'Work', role: 'other', kind: 'container', selectable: true, unread_count: 0, total_count: 0, parent_remote_id: null },
    ] })
    }
    if (url.pathname === '/api/mail/accounts/acc-2/folder-stats') {
      if (options.failAcc2Stats) return json({ detail: 'folder stats unavailable' }, 500)
      return json({ account_id: 'acc-2', folders: [{ folder_id: 'inbox-2', remote_id: 'INBOX', name: 'INBOX', role: 'inbox', kind: 'container', selectable: true, unread_count: 1, total_count: 4 }] })
    }
    if (url.pathname === '/api/sidebar/layout' && method === 'PUT') {
      if (options.failLayout) return json({ detail: 'layout failed' }, 500)
      const layout = JSON.parse(String(init?.body)) as {
        expected_revision: string
        group_ids: string[]
        master_account_ids: string[]
        ungrouped_account_ids: string[]
        group_account_ids: Record<string, string[]>
      }
      if (options.staleLayout || layout.expected_revision !== currentLayout.revision) return json({ detail: 'stale layout' }, 409)
      const ownerByAccount = new Map<string, string>()
      for (const [groupId, memberIds] of Object.entries(layout.group_account_ids)) {
        for (const id of memberIds) ownerByAccount.set(id, groupId)
      }
      const ungrouped = new Set(layout.ungrouped_account_ids)
      currentAccounts = currentAccounts.map((account) => ({
        ...account,
        group_id: ownerByAccount.get(account.id) || (ungrouped.has(account.id) ? null : account.group_id),
      }))
      revision += 1
      currentLayout = {
        revision: String(revision).padStart(64, '0'),
        group_ids: layout.group_ids,
        master_account_ids: layout.master_account_ids,
        ungrouped_account_ids: layout.ungrouped_account_ids,
        group_account_ids: layout.group_account_ids,
      }
      return new Response(null, { status: 204 })
    }
    if (url.pathname === '/api/sidebar/layout/default-order') {
      if (options.failLayout) return json({ detail: 'layout failed' }, 500)
      const body = JSON.parse(String(init?.body || '{}')) as { expected_revision: string }
      if (body.expected_revision !== currentLayout.revision) return json({ detail: 'stale layout' }, 409)
      revision += 1
      currentLayout = { ...currentLayout, revision: String(revision).padStart(64, '0') }
      return new Response(null, { status: 204 })
    }
    return json({ detail: `unexpected ${url.pathname}` }, 404)
  }))
  return calls
}

function createDataTransfer() {
  let payload = ''
  return { effectAllowed: '', dropEffect: '', setData: vi.fn((_type: string, value: string) => { payload = value }), getData: vi.fn(() => payload) }
}

function dispatchDrag(element: Element, type: 'dragstart' | 'dragend' | 'drop', dataTransfer = createDataTransfer()) {
  const event = new Event(type, { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'dataTransfer', { value: dataTransfer })
  element.dispatchEvent(event)
  return dataTransfer
}

describe('<Sidebar />', () => {
  beforeEach(() => {
    useMailStore.setState({
      view: { type: 'allInbox' }, listFilter: 'all',
      mobileSidebarOpen: false,
      sidebarSections: { allAccounts: true, accountList: true },
      expandedSidebarGroups: [], expandedSidebarCategories: [], expandedSidebarAccounts: [],
    })
  })

  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    __resetCsrfForTests()
    resetPreferenceSync()
    localStorage.clear()
  })

  it('filters group and master account entries independently by email, domain, and display name', async () => {
    mockApi({
      displayNameAcc1: 'Finance Operations',
      additionalAccounts: [{ id: 'acc-3', email: 'records@b.example', group_id: 'group-2', display_name: 'Quarterly Reports' }],
    })
    useMailStore.setState({ expandedSidebarCategories: ['all:inbox', 'group:group-1:inbox', 'group:group-2:inbox'] })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="搜索分组 税务归档"]')).not.toBeNull())

    await click(container.querySelector('[aria-label="搜索分组 税务归档"]'))
    const groupOneSearch = container.querySelector('input[aria-label="搜索分组账号：税务归档"]') as HTMLInputElement
    await waitFor(() => expect(document.activeElement).toBe(groupOneSearch))
    await click(container.querySelector('[aria-label="搜索分组 归档项目"]'))
    await click(container.querySelector('[aria-label="搜索账号列表"]'))
    const groupTwoSearch = container.querySelector('input[aria-label="搜索分组账号：归档项目"]') as HTMLInputElement
    const masterSearch = container.querySelector('input[aria-label="搜索账号列表"]') as HTMLInputElement
    await waitFor(() => expect(document.activeElement).toBe(masterSearch))
    await typeInto(groupOneSearch, 'Z.EXAMPLE')
    await typeInto(groupTwoSearch, ' quarterly ')
    await typeInto(masterSearch, ' NOTES@A.EXAMPLE ')

    const groupOne = container.querySelector('[data-group-id="group-1"]')!
    const groupTwo = container.querySelector('[data-group-id="group-2"]')!
    const masterList = container.querySelector('.tree-account-list')!
    expect([...groupOne.querySelectorAll('.tree-account-block')].map((row) => row.getAttribute('data-account-id'))).toEqual(['acc-1'])
    expect([...groupTwo.querySelectorAll('.tree-account-block')].map((row) => row.getAttribute('data-account-id'))).toEqual(['acc-3'])
    expect([...masterList.querySelectorAll('.tree-account-block')].map((row) => row.getAttribute('data-account-id'))).toEqual(['acc-2'])
    expect(groupOne.querySelectorAll('.tree-category-account')).toHaveLength(1)
    expect(groupTwo.querySelectorAll('.tree-category-account')).toHaveLength(1)
    expect(container.querySelector('[data-ui="SB12"]')?.closest('.tree-section')?.querySelectorAll('.tree-category-account')).toHaveLength(3)
    // p062: Group account count badge is removed
    expect(groupOne.querySelector('.tree-count')).toBeNull()
    expect(useMailStore.getState().view).toEqual({ type: 'allInbox' })
    expect(useMailStore.getState().search).toBe('')
  })

  it('filters accounts by recipient aliases in group and master searches', async () => {
    mockApi({
      additionalAccounts: [
        {
          id: 'acc-alias',
          email: 'fengandelliot@gmail.com',
          group_id: 'group-1',
          recipient_addresses: ['f.eng@gmail.com', 'zzz001@zzzkkkccc.site'],
        },
      ],
    })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="搜索分组 税务归档"]')).not.toBeNull())

    await click(container.querySelector('[aria-label="搜索分组 税务归档"]'))
    const groupSearch = container.querySelector('input[aria-label="搜索分组账号：税务归档"]') as HTMLInputElement
    await typeInto(groupSearch, 'zzz001')

    const groupOne = container.querySelector('[data-group-id="group-1"]')!
    expect([...groupOne.querySelectorAll('.tree-account-block')].map((row) => row.getAttribute('data-account-id'))).toEqual(['acc-alias'])

    await typeInto(groupSearch, 'f.eng')
    expect([...groupOne.querySelectorAll('.tree-account-block')].map((row) => row.getAttribute('data-account-id'))).toEqual(['acc-alias'])
  })

  it('closes every open sidebar search on a single outside pointerdown', async () => {
    mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="搜索分组 税务归档"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="搜索分组 税务归档"]'))
    await click(container.querySelector('[aria-label="搜索分组 归档项目"]'))
    expect(container.querySelectorAll('.tree-account-search')).toHaveLength(2)
    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    await waitFor(() => expect(container.querySelectorAll('.tree-account-search')).toHaveLength(0))
  })

  it('shows no matches for disabled accounts and restores local expansion and focus when search closes', async () => {
    mockApi({ disabledAcc1: true, displayNameAcc1: 'Finance Operations' })
    useMailStore.setState({ sidebarSections: { allAccounts: true, accountList: false } })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="搜索分组 税务归档"]')).not.toBeNull())
    const groupTrigger = container.querySelector('[aria-label="搜索分组 税务归档"]') as HTMLButtonElement
    await click(groupTrigger)
    const groupSearch = container.querySelector('input[aria-label="搜索分组账号：税务归档"]') as HTMLInputElement
    await typeInto(groupSearch, 'finance')
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"] .tree-no-search-results')?.textContent).toBe('未找到匹配账号'))
    expect(container.querySelector('[data-group-id="group-1"] .tree-account-block[data-account-id="acc-1"]')).toBeNull()
    expect(localStorage.getItem('mail-ui-storage')).not.toContain('finance')
    await click(container.querySelector('[aria-label="清除分组搜索 税务归档"]'))
    expect(groupSearch.value).toBe('')
    await waitFor(() => expect(document.activeElement).toBe(groupSearch))
    expect(container.querySelector('[data-group-id="group-1"] .tree-no-search-results')).toBeNull()
    await typeInto(groupSearch, 'finance')
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"] .tree-no-search-results')).not.toBeNull())

    const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
    await act(async () => { groupSearch.dispatchEvent(escape) })
    await waitFor(() => {
      expect(container.querySelector('input[aria-label="搜索分组账号：税务归档"]')).toBeNull()
      expect(container.querySelector('[data-group-id="group-1"] .tree-group-children')).toBeNull()
      expect(document.activeElement).toBe(groupTrigger)
    })

    const masterTrigger = container.querySelector('[aria-label="搜索账号列表"]') as HTMLButtonElement
    await click(masterTrigger)
    const masterSearch = container.querySelector('input[aria-label="搜索账号列表"]') as HTMLInputElement
    expect(masterSearch).not.toBeNull()
    expect(container.querySelector('.tree-account-list')).not.toBeNull()
    await typeInto(masterSearch, 'will-clear')
    await click(container.querySelector('[aria-label="清除账号列表搜索"]'))
    expect(masterSearch.value).toBe('')
    await waitFor(() => expect(document.activeElement).toBe(masterSearch))
    await typeInto(masterSearch, 'not-found')
    await click(container.querySelector('[aria-label="关闭账号列表搜索"]'))
    await waitFor(() => {
      expect(container.querySelector('input[aria-label="搜索账号列表"]')).toBeNull()
      expect(container.querySelector('.tree-account-list')).toBeNull()
      expect(document.activeElement).toBe(masterTrigger)
    })
    expect(useMailStore.getState().sidebarSections.accountList).toBe(false)
    await click(masterTrigger)
    expect((container.querySelector('input[aria-label="搜索账号列表"]') as HTMLInputElement).value).toBe('')
  })

  it('closes scoped search on outside pointerdown and outside focusout (p045)', async () => {
    mockApi()
    useMailStore.setState({ sidebarSections: { allAccounts: true, accountList: true } })
    const { container } = await render(<Sidebar />)

    // 1. Group search outside pointerdown closes search
    await waitFor(() => expect(container.querySelector('[aria-label="搜索分组 税务归档"]')).not.toBeNull())
    const groupTrigger = container.querySelector('[aria-label="搜索分组 税务归档"]') as HTMLButtonElement
    await click(groupTrigger)
    const groupSearch = container.querySelector('input[aria-label="搜索分组账号：税务归档"]') as HTMLInputElement
    expect(groupSearch).not.toBeNull()
    await typeInto(groupSearch, 'corp')

    // Click outside: dispatch pointerdown on document.body
    await act(async () => {
      document.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }))
    })
    await waitFor(() => {
      expect(container.querySelector('input[aria-label="搜索分组账号：税务归档"]')).toBeNull()
    })

    // 2. Master search outside focusout closes search
    const masterTrigger = container.querySelector('[aria-label="搜索账号列表"]') as HTMLButtonElement
    await click(masterTrigger)
    const masterSearch = container.querySelector('input[aria-label="搜索账号列表"]') as HTMLInputElement
    expect(masterSearch).not.toBeNull()
    await typeInto(masterSearch, 'test')

    // Focus out to an external element (new group button)
    const newGroupBtn = container.querySelector('[aria-label="新建分组"]') as HTMLButtonElement
    await act(async () => {
      masterSearch.dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: newGroupBtn }))
      newGroupBtn.focus()
      await new Promise((r) => requestAnimationFrame(r))
    })
    await waitFor(() => {
      expect(container.querySelector('input[aria-label="搜索账号列表"]')).toBeNull()
    })
  })

  it('navigates on the first click of a folder row found via master search (appendix)', async () => {
    mockApi()
    useMailStore.setState({ sidebarSections: { allAccounts: true, accountList: true } })
    const { container } = await render(<Sidebar />)
    // Expand the account first so its folders are loaded, then filter.
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"] .tree-disclosure')).not.toBeNull())
    const masterAccount = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')
    await click(masterAccount?.querySelector('.tree-disclosure') || null)
    await waitFor(() => expect(masterAccount?.textContent).toContain('收件箱'))
    await click(container.querySelector('[aria-label="搜索账号列表"]'))
    const masterSearch = container.querySelector('input[aria-label="搜索账号列表"]') as HTMLInputElement
    await typeInto(masterSearch, 'finance')

    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')
    expect(account).not.toBeNull()
    const row = [...account!.querySelectorAll('.tree-folder-row')]
      .find((r) => r.querySelector('.tree-label')?.textContent === '收件箱') as HTMLButtonElement
    expect(row).toBeTruthy()

    // Real press gesture: pointerdown first. Pre-fix, the pointerdown
    // dismiss closed the search immediately; the tree re-rendered from
    // filtered results back to the full tree and the pressed row was
    // unmounted before the click landed, so only the second click
    // navigated. The close must therefore not happen at pointerdown.
    await act(async () => {
      row.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }))
    })
    expect(container.querySelector('input[aria-label="搜索账号列表"]')).not.toBeNull()
    await click(row)
    expect(useMailStore.getState().view).toMatchObject({ type: 'folder', accountId: 'acc-1', folderId: 'inbox-1' })
    await act(async () => { await new Promise((r) => requestAnimationFrame(r)) })
    await waitFor(() => {
      expect(container.querySelector('input[aria-label="搜索账号列表"]')).toBeNull()
    })
  })

  it('navigates on the first click of a folder row found via group search (appendix)', async () => {
    mockApi()
    useMailStore.setState({ sidebarSections: { allAccounts: true, accountList: true }, expandedSidebarGroups: ['group-1'] })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="搜索分组 税务归档"]')).not.toBeNull())
    // Expand the account inside the group first so its folders are loaded.
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"] .tree-account-block[data-account-id="acc-1"] .tree-disclosure')).not.toBeNull())
    const groupAccount0 = container.querySelector('[data-group-id="group-1"] .tree-account-block[data-account-id="acc-1"]')
    await click(groupAccount0?.querySelector('.tree-disclosure') || null)
    await waitFor(() => expect(groupAccount0?.textContent).toContain('收件箱'))
    await click(container.querySelector('[aria-label="搜索分组 税务归档"]'))
    const groupSearch = container.querySelector('input[aria-label="搜索分组账号：税务归档"]') as HTMLInputElement
    await typeInto(groupSearch, 'finance')

    const group = container.querySelector('[data-group-id="group-1"]')
    const account = group?.querySelector('.tree-account-block[data-account-id="acc-1"]')
    expect(account).not.toBeNull()
    const row = [...account!.querySelectorAll('.tree-folder-row')]
      .find((r) => r.querySelector('.tree-label')?.textContent === '收件箱') as HTMLButtonElement
    expect(row).toBeTruthy()

    await act(async () => {
      row.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }))
    })
    expect(container.querySelector('input[aria-label="搜索分组账号：税务归档"]')).not.toBeNull()
    await click(row)
    expect(useMailStore.getState().view).toMatchObject({ type: 'folder', accountId: 'acc-1', folderId: 'inbox-1' })
    await act(async () => { await new Promise((r) => requestAnimationFrame(r)) })
    await waitFor(() => {
      expect(container.querySelector('input[aria-label="搜索分组账号：税务归档"]')).toBeNull()
    })
  })

  it('disables account dragging and drop targets inside filtered group and master lists', async () => {
    const calls = mockApi({ additionalAccounts: [{ id: 'acc-3', email: 'records@b.example', group_id: 'group-2' }] })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-list .tree-account-block[data-account-id="acc-2"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="搜索分组 税务归档"]'))
    await typeInto(container.querySelector('input[aria-label="搜索分组账号：税务归档"]'), 'finance')

    const groupOne = container.querySelector('[data-group-id="group-1"]')!
    const filteredAccount = groupOne.querySelector('.tree-account-block[data-account-id="acc-1"]')!
    const groupHeading = groupOne.querySelector('.tree-group-heading')!
    expect(filteredAccount.getAttribute('draggable')).toBe('false')
    expect(groupHeading.getAttribute('draggable')).toBe('false')
    const blockedStart = new Event('dragstart', { bubbles: true, cancelable: true })
    Object.defineProperty(blockedStart, 'dataTransfer', { value: createDataTransfer() })
    filteredAccount.dispatchEvent(blockedStart)
    expect(blockedStart.defaultPrevented).toBe(true)
    const sourceTransfer = dispatchDrag(container.querySelector('.tree-account-list .tree-account-block[data-account-id="acc-2"]')!, 'dragstart')
    const blockedGroupDrop = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(blockedGroupDrop, 'dataTransfer', { value: sourceTransfer })
    groupOne.dispatchEvent(blockedGroupDrop)
    expect(blockedGroupDrop.defaultPrevented).toBe(true)
    expect(calls.filter((call) => call.method === 'PUT')).toHaveLength(0)

    await click(container.querySelector('[aria-label="搜索账号列表"]'))
    await typeInto(container.querySelector('input[aria-label="搜索账号列表"]'), 'notes')
    const masterList = container.querySelector('.tree-account-list')!
    expect(masterList.querySelector('.tree-account-block[data-account-id="acc-2"]')?.getAttribute('draggable')).toBe('false')
    await click(container.querySelector('[aria-label="展开分组 归档项目"]'))
    const groupAccount = container.querySelector('[data-group-id="group-2"] .tree-account-block[data-account-id="acc-3"]')!
    const groupTransfer = dispatchDrag(groupAccount, 'dragstart')
    const blockedMasterDrop = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(blockedMasterDrop, 'dataTransfer', { value: groupTransfer })
    masterList.dispatchEvent(blockedMasterDrop)
    expect(blockedMasterDrop.defaultPrevented).toBe(true)
    expect(calls.filter((call) => call.method === 'PUT')).toHaveLength(0)
  })

  it('copies account addresses without toggling navigation or folder expansion', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    mockApi()
    useMailStore.setState({
      expandedSidebarGroups: ['group-1'],
      expandedSidebarCategories: ['all:inbox', 'group:group-1:inbox'],
    })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-list .tree-account-block[data-account-id="acc-2"]')).not.toBeNull())
    const originalView = useMailStore.getState().view
    const originalExpandedAccounts = useMailStore.getState().expandedSidebarAccounts

    await click(container.querySelector('.tree-category-account-row button[aria-label="复制邮箱地址 finance@z.example"]'))
    expect(writeText).toHaveBeenLastCalledWith('finance@z.example')
    expect(useMailStore.getState().view).toEqual(originalView)
    await click(container.querySelector('.tree-account-list .tree-account-block[data-account-id="acc-2"] button[aria-label="复制邮箱地址 notes@a.example"]'))
    expect(writeText).toHaveBeenLastCalledWith('notes@a.example')
    expect(useMailStore.getState().view).toEqual(originalView)
    expect(useMailStore.getState().expandedSidebarAccounts).toEqual(originalExpandedAccounts)
    expect(container.querySelector('.tree-account-list .tree-account-block[data-account-id="acc-2"] .tree-folder-list')).toBeNull()
  })

  it('keeps all six existing global categories and renders only user groups', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelectorAll('[data-ui="SB13"]')).toHaveLength(6))
    expect(container.textContent).toContain('所有账号')
    for (const label of ['所有收件箱', '所有未读', '已发邮件', '草稿箱', '废纸篓', '垃圾邮件']) {
      expect(container.textContent).toContain(label)
    }
    await waitFor(() => expect(container.textContent).toContain('税务归档'))
    expect(container.textContent).not.toContain('工作')
    expect(container.textContent).not.toContain('个人')
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"] .unread-badge')?.textContent).toBe('2'))
    expect(calls.filter((call) => call.url.includes('group_id=')).length).toBe(0)
    const globalInbox = [...container.querySelectorAll('.tree-category-row')].find((row) => row.textContent?.includes('所有收件箱'))
    expect(globalInbox?.querySelector('.unread-badge')?.textContent).toBe('3')
    await click(container.querySelector('[aria-label="展开 所有收件箱"]'))
    await waitFor(() => expect(container.querySelectorAll('.tree-category-account')).toHaveLength(2))
    const inboxAccountBadges = [...container.querySelectorAll('.tree-category-account')].map((row) => row.querySelector('.unread-badge')?.textContent)
    expect(inboxAccountBadges).toEqual(['1', '2'])
  })

  it('hides disabled accounts from every sidebar entry without changing the full layout snapshot', async () => {
    const calls = mockApi({ disabledAcc1: true })
    useMailStore.setState({
      view: { type: 'account', accountId: 'acc-1', email: 'finance@z.example' },
      selectedKey: 'mail:acc-1:message-1',
      selectedIds: ['mail:acc-1:message-1'],
      search: 'stale search',
    })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(useMailStore.getState().view).toEqual({ type: 'allInbox' }))
    expect(useMailStore.getState().selectedKey).toBeNull()
    expect(useMailStore.getState().selectedIds).toEqual([])
    expect(useMailStore.getState().search).toBe('')
    expect(container.querySelector('.tree-account-block[data-account-id="acc-1"]')).toBeNull()
    expect(container.querySelector('.tree-account-block[data-account-id="acc-2"]')).not.toBeNull()
    await click(container.querySelector('[aria-label="展开 所有收件箱"]'))
    expect(container.querySelector('.tree-category-account')?.textContent).not.toContain('finance@z.example')
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    expect(container.querySelector('[data-group-id="group-1"] .tree-account-block[data-account-id="acc-1"]')).toBeNull()
    // p062: Group account count badge is removed
    expect(container.querySelector('[data-group-id="group-1"] .tree-count')).toBeNull()
    expect(calls.some((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')).toBe(false)
  })

  it('surfaces one failed statistics request as unknown counts without per-account fan-out', async () => {
    const calls = mockApi({ disabledAcc1: true, failStats: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-account-id="acc-2"] .unread-badge-unknown')?.textContent).toBe('-'))
    expect(calls.some((call) => call.url.includes('/folder-stats'))).toBe(false)
    expect(calls.filter((call) => call.url.startsWith('/api/mail/stats'))).toHaveLength(1)
  })

  it('shows zero unread and no account rows when all accounts are disabled', async () => {
    const calls = mockApi({ disabledAcc1: true, disabledAcc2: true, failStats: true, failAcc1Stats: true, failAcc2Stats: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block')).toBeNull())
    expect(container.querySelector('.unread-badge')).toBeNull()
    expect(calls.some((call) => call.url.includes('/folder-stats'))).toBe(false)
  })

  it('updates global, group, and account unread badges before the read request settles', async () => {
    mockApi()
    const originalFetch = vi.mocked(fetch)
    let releaseRead!: () => void
    let readStarted!: () => void
    const started = new Promise<void>((resolve) => { readStarted = resolve })
    const gate = new Promise<void>((resolve) => { releaseRead = resolve })
    vi.stubGlobal('fetch', vi.fn(async (url: string | URL, init?: RequestInit) => {
      if (String(url).endsWith('/read')) {
        readStarted()
        await gate
      }
      return originalFetch(url, init)
    }))
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"] .unread-badge')?.textContent).toBe('2'))
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))

    const mutation = setReadOptimistic([{
      id: 'read-acc1',
      subject: 'Unread',
      from: 'sender@example.test',
      is_read: false,
      is_flagged: false,
      has_attachments: false,
      accountEmail: 'finance@z.example',
      accountId: 'acc-1',
      locations: [{ folder_id: 'inbox-1', role: 'inbox' }],
    }], true)

    await started
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"] .unread-badge')?.textContent).toBe('1'))
    expect(container.querySelector('[data-ui="SB13"][aria-label="所有收件箱"] .unread-badge')?.textContent).toBe('2')
    expect(container.querySelector('.tree-account-block[data-account-id="acc-1"] .unread-badge')?.textContent).toBe('1')
    releaseRead()
    await mutation
    await waitFor(() => expect(container.querySelector('[data-ui="SB13"][aria-label="所有收件箱"] .unread-badge')?.textContent).toBe('2'))
  })

  it('focuses and traps keyboard focus inside the mobile navigation dialog', async () => {
    const previousWidth = window.innerWidth
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 })
    window.dispatchEvent(new Event('resize'))
    useMailStore.setState({ mobileSidebarOpen: true })
    mockApi()

    const { container } = await render(<Sidebar />)
    try {
      await waitFor(() => expect(container.querySelector('aside[role="dialog"][aria-modal="true"]')).not.toBeNull())
      const dialog = container.querySelector('aside[role="dialog"]')!
      const focusableElements = () => Array.from(dialog.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      )).filter((element) => element.getAttribute('aria-hidden') !== 'true')

      await waitFor(() => expect(document.activeElement).toBe(focusableElements()[0]))
      await waitFor(() => expect(focusableElements().length).toBeGreaterThan(2))
      const focusable = focusableElements()
      const first = focusable[0]
      const last = focusable[focusable.length - 1]

      last.focus()
      await act(async () => {
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }))
      })
      expect(document.activeElement).toBe(first)

      first.focus()
      await act(async () => {
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true }))
      })
      expect(document.activeElement).toBe(last)
    } finally {
      useMailStore.getState().closeMobileSidebar()
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: previousWidth })
      window.dispatchEvent(new Event('resize'))
    }
  })

  it('opens a group, navigates all categories, and expands the same account in both lists', async () => {
    mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="展开分组 税务归档"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    const groupCategories = container.querySelectorAll('.tree-group-children .tree-category-row')
    expect(groupCategories).toHaveLength(6)
    await click([...groupCategories].find((node) => node.textContent?.includes('所有未读')) || null)
    expect(useMailStore.getState().view).toEqual({ type: 'group', groupId: 'group-1', groupName: '税务归档', category: 'unread' })
    expect(useMailStore.getState().listFilter).toBe('unread')

    const masterAccount = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')
    expect(masterAccount).not.toBeNull()
    await click(masterAccount?.querySelector('.tree-disclosure') || null)
    await waitFor(() => expect(masterAccount?.textContent).toContain('收件箱'))
    expect(masterAccount?.querySelector('.tree-folder-row')).not.toBeNull()
  })

  it('disambiguates same-role folders while keeping each folder id navigable', async () => {
    mockApi({ duplicateInboxFoldersAcc1: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-account-id="acc-1"] .tree-disclosure')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-account-id="acc-1"]')!
    await click(account.querySelector('.tree-disclosure'))

    await waitFor(() => expect(
      [...account.querySelectorAll('.tree-folder-row')]
        .filter((row) => row.querySelector('.tree-label')?.textContent?.startsWith('收件箱')),
    ).toHaveLength(2))
    const inboxRows = [...account.querySelectorAll('.tree-folder-row')]
      .filter((row) => row.querySelector('.tree-label')?.textContent?.startsWith('收件箱'))
    const labels = inboxRows.map((row) => row.querySelector('.tree-label')?.textContent)
    expect(new Set(labels).size).toBe(2)

    const inboxRow = inboxRows.find((row) => row.querySelector('.tree-label')?.textContent?.includes('INBOX'))!
    const aliasRow = inboxRows.find((row) => row !== inboxRow)!
    await click(inboxRow)
    expect(useMailStore.getState().view).toMatchObject({ type: 'folder', folderId: 'inbox-1' })
    await click(aliasRow)
    expect(useMailStore.getState().view).toMatchObject({ type: 'folder', folderId: 'inbox-alias' })
  })

  it('shows a noselect parent as a disabled container without an unknown-count badge', async () => {
    mockApi({ nonSelectableParentAcc1: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-account-id="acc-1"] .tree-disclosure')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-account-id="acc-1"]')!
    await click(account.querySelector('.tree-disclosure'))

    await waitFor(() => expect(account.textContent).toContain('QQ邮件订阅'))
    const parentRow = [...account.querySelectorAll('.tree-folder-row')]
      .find((row) => row.querySelector('.tree-label')?.textContent === '其他文件夹') as HTMLButtonElement
    const childRow = [...account.querySelectorAll('.tree-folder-row')]
      .find((row) => row.querySelector('.tree-label')?.textContent === 'QQ邮件订阅')
    expect(parentRow.disabled).toBe(true)
    expect(parentRow.querySelector('.unread-badge')).toBeNull()
    expect(childRow?.getAttribute('style')).toContain('padding-left: 72px')

    await click(childRow ?? null)
    expect(useMailStore.getState().view).toMatchObject({ type: 'folder', folderId: 'qq-subscription' })
  })

  it('renders inbox before unread, followed by other folders with aligned indent (p051)', async () => {
    mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-account-id="acc-1"] .tree-disclosure')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-account-id="acc-1"]')!
    await click(account.querySelector('.tree-disclosure'))

    await waitFor(() => expect(account.textContent).toContain('收件箱'))
    const folderRows = [...account.querySelectorAll('.tree-folder-row')]
    const labels = folderRows.map((row) => row.querySelector('.tree-label')?.textContent?.trim())

    const inboxIdx = labels.indexOf('收件箱')
    const unreadIdx = labels.indexOf('未读邮件')
    expect(inboxIdx).toBeGreaterThanOrEqual(0)
    expect(unreadIdx).toBeGreaterThanOrEqual(0)
    expect(inboxIdx).toBeLessThan(unreadIdx)

    // Check padding of inbox and unread (depth=2: 48px)
    expect(folderRows[inboxIdx].getAttribute('style')).toContain('padding-left: 48px')
    expect(folderRows[unreadIdx].getAttribute('style')).toContain('padding-left: 48px')
  })

  it('persists account-list reorder without changing existing group membership', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelectorAll('.tree-account-block[data-drop-list="master"]')).toHaveLength(2))
    const source = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')!
    const target = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    const dataTransfer = createDataTransfer()
    await act(async () => { dispatchDrag(source, 'dragstart', dataTransfer) })
    await act(async () => { dispatchDrag(target, 'drop', dataTransfer) })
    await waitFor(() => expect(calls.some((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')).toBe(true))
    const request = calls.find((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')
    const body = JSON.parse(request?.body || '{}')
    expect(body.master_account_ids).toEqual(['acc-2', 'acc-1'])
    expect(body.group_account_ids['group-1']).toEqual(['acc-1'])
    expect(body.ungrouped_account_ids).toEqual(['acc-2'])
  })

  it('clears selected message state after a successful account membership change', async () => {
    const calls = mockApi()
    useMailStore.setState({ selectedKey: 'mail-acc-2', selectedIds: ['mail-acc-2'] })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="展开分组 税务归档"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    const source = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')!
    const target = container.querySelector('.tree-account-block[data-drop-list="group:group-1"][data-account-id="acc-1"]')!
    const dataTransfer = createDataTransfer()
    await act(async () => { dispatchDrag(source, 'dragstart', dataTransfer) })
    await act(async () => { dispatchDrag(target, 'drop', dataTransfer) })
    await waitFor(() => expect(calls.some((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')).toBe(true))
    const request = calls.find((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')
    expect(JSON.parse(request?.body || '{}').group_account_ids['group-1']).toEqual(['acc-2', 'acc-1'])
    expect(useMailStore.getState().selectedKey).toBeNull()
    expect(useMailStore.getState().selectedIds).toEqual([])
  })

  it('moves a grouped account to the ungrouped list when dropped on a master-list account row', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="展开分组 税务归档"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    const source = container.querySelector('.tree-account-block[data-drop-list="group:group-1"][data-account-id="acc-1"]')!
    const target = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')!
    const dataTransfer = createDataTransfer()
    await act(async () => { dispatchDrag(source, 'dragstart', dataTransfer) })
    await act(async () => { dispatchDrag(target, 'drop', dataTransfer) })
    await waitFor(() => expect(calls.some((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')).toBe(true))
    const body = JSON.parse(calls.find((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')?.body || '{}')
    expect(body.group_account_ids['group-1']).toEqual([])
    expect(body.ungrouped_account_ids).toEqual(['acc-1', 'acc-2'])
  })

  it('refreshes the derived group unread badge after account membership changes', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"] .unread-badge')?.textContent).toBe('2'))
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    const source = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')!
    const target = container.querySelector('.tree-account-block[data-drop-list="group:group-1"][data-account-id="acc-1"]')!
    const dataTransfer = createDataTransfer()
    await act(async () => { dispatchDrag(source, 'dragstart', dataTransfer) })
    await act(async () => { dispatchDrag(target, 'drop', dataTransfer) })
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"] .unread-badge')?.textContent).toBe('3'))
    expect(calls.filter((call) => call.url.startsWith('/api/mail/stats')).length).toBeGreaterThanOrEqual(2)
    expect(calls.some((call) => call.url.includes('group_id='))).toBe(false)
  })

  it('builds group memberships in display order, including empty groups (A92)', () => {
    const memberAccounts = [
      { id: 'm-2', email: 'b@x.test', group_id: 'group-1', group_order: 2 },
      { id: 'm-1', email: 'a@x.test', group_id: 'group-1', group_order: 1 },
      { id: 'm-3', email: 'c@x.test', group_id: null },
    ] as unknown as AccountSummary[]
    const memberships = buildSidebarMemberships(memberAccounts, groups as never)
    expect(memberships.get('group-1')).toEqual(['m-1', 'm-2'])
    expect(memberships.get('group-2')).toEqual([])
    expect(memberships.has('group-1')).toBe(true)
  })

  it('reports layout readiness only when the snapshot mirrors the derived layout (A92)', () => {
    const memberships = new Map([['group-1', ['acc-1']], ['group-2', []]])
    const base = {
      groupsReady: true,
      accountsReady: true,
      groups: groups as never,
      masterIds: ['acc-1', 'acc-2'],
      ungroupedIds: ['acc-2'],
      memberships,
    }
    const snapshot = {
      revision: 'r1',
      group_ids: ['group-1', 'group-2'],
      master_account_ids: ['acc-1', 'acc-2'],
      ungrouped_account_ids: ['acc-2'],
      group_account_ids: { 'group-1': ['acc-1'], 'group-2': [] },
    }
    expect(isSidebarLayoutReady({ ...base, layoutSnapshot: snapshot as never })).toBe(true)
    expect(isSidebarLayoutReady({ ...base, layoutSnapshot: undefined })).toBe(false)
    expect(isSidebarLayoutReady({ ...base, groupsReady: false, layoutSnapshot: snapshot as never })).toBe(false)
    expect(isSidebarLayoutReady({ ...base, layoutSnapshot: { ...snapshot, master_account_ids: ['acc-2', 'acc-1'] } as never })).toBe(false)
    expect(isSidebarLayoutReady({ ...base, layoutSnapshot: { ...snapshot, group_account_ids: { 'group-1': [], 'group-2': [] } } as never })).toBe(false)
  })

  it('recomputes stats against the new account set when the enabled accounts change (A19)', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-category-row[aria-label="所有收件箱"] .unread-badge')?.textContent).toBe('3'))
    const statsCallsBefore = calls.filter((call) => call.url.startsWith('/api/mail/stats')).length

    // acc-2 leaves the account set (e.g. deleted in Settings): the stats
    // query must run again for the remaining set instead of serving the
    // numbers computed over the old membership.
    const cachedAccounts = queryClient.getQueryData<AccountSummary[]>(queryKeys.accounts) || []
    await act(async () => {
      queryClient.setQueryData(queryKeys.accounts, cachedAccounts.filter((account) => account.id !== 'acc-2'))
    })

    await waitFor(() => expect(calls.filter((call) => call.url.startsWith('/api/mail/stats')).length).toBeGreaterThan(statsCallsBefore))
    const statsQueries = queryClient.getQueryCache().findAll()
      .filter((query) => query.queryKey[0] === 'mail-core' && query.queryKey[1] === 'stats' && query.queryKey[2])
    expect(statsQueries.length).toBeGreaterThan(0)
    const latestStats = statsQueries[statsQueries.length - 1].state.data as
      | { accounts: Array<{ account_id: string; unread_count: number | null }> }
      | undefined
    expect(latestStats?.accounts.find((entry) => entry.account_id === 'acc-1')?.unread_count).toBe(2)
    expect(statsQueries[statsQueries.length - 1].queryKey[2]).toBe('acc-1')
  })

  it('shows the backend account-load error and retries the account query', async () => {
    const calls = mockApi({ failAccounts: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.textContent).toContain('DB connection failed'), 3000)
    expect(container.querySelector('[role="alert"]')).not.toBeNull()
    expect(calls.some((call) => call.url.startsWith('/api/accounts'))).toBe(true)
  })

  it('reports a statistics-only failure separately from account loading', async () => {
    mockApi({ failStats: true, failAcc1Stats: true, failAcc2Stats: true })
    const { container } = await render(<Sidebar />)

    await waitFor(() => expect(container.querySelector('.tree-folder-status')?.textContent).toContain('未读统计暂不可用'), 3000)
    expect(container.querySelector('.tree-load-error')).toBeNull()
    expect(container.textContent).not.toContain('账户加载失败')
    expect(container.querySelector('.tree-folder-status .tree-retry')?.textContent).toBe('重试统计')
  })

  it('preheats folder stats with one include_folders request and no per-account fan-out', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-category-row[aria-label="所有收件箱"] .unread-badge')?.textContent).toBe('3'))
    const statsCalls = calls.filter((call) => call.url.startsWith('/api/mail/stats'))
    expect(statsCalls).toHaveLength(1)
    expect(statsCalls[0].url).toContain('include_folders=true')
    expect(calls.some((call) => call.url.includes('/folder-stats'))).toBe(false)
  })

  it('uses the server fault_exempt flag for group and account badges', async () => {
    const calls = mockApi()
    const mockedFetch = vi.mocked(fetch)
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).startsWith('/api/mail/stats')) {
        return json({
          total_unread: 1,
          total_count: 4,
          accounts: [
            { account_id: 'acc-1', unread_count: null, total_count: null, fault_exempt: true },
            { account_id: 'acc-2', unread_count: 1, total_count: 4, fault_exempt: false },
          ],
          folder_stats_by_account: null,
        })
      }
      return mockedFetch(url, init)
    }))
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-category-row[aria-label="所有收件箱"] .unread-badge')?.textContent).toBe('1'))
    expect(container.querySelector('[data-group-id="group-1"] .unread-badge-unknown')).toBeNull()
    expect(container.querySelector('.tree-account-block[data-account-id="acc-1"] .unread-badge-unknown')).toBeNull()
    expect(calls.some((call) => call.url.includes('/folder-stats'))).toBe(false)
  })

  it('shows unknown global, account, and group unread counts when one account stats source fails', async () => {
    mockApi({ failStats: true, failAcc1Stats: true })
    const result = await render(<Sidebar />)
    await waitFor(() => expect(result.container.querySelector('.unread-badge-unknown')?.textContent).toBe('-'))
    expect(result.container.querySelector('[data-group-id="group-1"] .unread-badge-unknown')?.textContent).toBe('-')
    expect(result.container.querySelector('.tree-account-block[data-account-id="acc-1"] .unread-badge-unknown')?.textContent).toBe('-')
    expect(result.container.querySelectorAll('.unread-badge-unknown').length).toBeGreaterThanOrEqual(2)
  })

  it('treats accounts missing from a successful global stats response as unknown', async () => {
    mockApi({ partialStats: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-category-row[aria-label="所有收件箱"] .unread-badge-unknown')?.textContent).toBe('-'))
    expect(container.querySelector('[data-group-id="group-1"] .unread-badge-unknown')?.textContent).toBe('-')
    expect(container.querySelector('.tree-account-block[data-account-id="acc-1"] .unread-badge-unknown')?.textContent).toBe('-')
  })


  it('retries a failed account folder-tree load', async () => {
    const calls = mockApi({ failAcc1Stats: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-account-id="acc-1"]')!
    await click(account.querySelector('.tree-account-select'))

    await waitFor(() => expect(account.querySelector('.tree-folder-status')?.textContent).toContain('文件夹加载失败'), 3000)
    const retry = account.querySelector('.tree-folder-status .tree-retry') as HTMLButtonElement
    expect(retry.textContent).toBe('重试')
    const previousCalls = calls.filter((call) => call.url === '/api/mail/accounts/acc-1/folder-stats').length

    await click(retry)
    await waitFor(() => expect(calls.filter((call) => call.url === '/api/mail/accounts/acc-1/folder-stats').length).toBeGreaterThan(previousCalls))
  })

  it('account title and disclosure both toggle the folder tree without selecting a mail view', async () => {
    mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    const title = account.querySelector('.tree-account-select')!
    expect(title.getAttribute('aria-expanded')).toBe('false')
    await click(title)
    expect(title.getAttribute('aria-expanded')).toBe('true')
    await waitFor(() => expect(account.textContent).toContain('收件箱'))
    expect(useMailStore.getState().view).toEqual({ type: 'allInbox' })
    await click(title)
    await waitFor(() => expect(account.textContent).not.toContain('收件箱'))
  })

  it('rejects a same-account drop and clears a cancelled group drag before an external drop', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="展开分组 税务归档"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    const source = container.querySelector('.tree-account-block[data-drop-list="group:group-1"][data-account-id="acc-1"]')!
    const transfer = createDataTransfer()
    await act(async () => { dispatchDrag(source, 'dragstart', transfer) })
    await act(async () => { dispatchDrag(source, 'drop', transfer) })
    expect(calls.some((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')).toBe(false)

    const group = container.querySelector('[data-group-id="group-1"] .tree-group-heading')!
    const groupTransfer = createDataTransfer()
    await act(async () => { dispatchDrag(group, 'dragstart', groupTransfer) })
    await act(async () => { dispatchDrag(group, 'dragend', groupTransfer) })
    const external = createDataTransfer()
    external.setData('text/plain', 'external text')
    await act(async () => { dispatchDrag(container.querySelector('[data-group-id="group-2"]')!, 'drop', external) })
    expect(calls.some((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')).toBe(false)
  })

  it('prevents overlapping layout saves while the first save is pending', async () => {
    let release!: (response: Response) => void
    let layoutCalls = 0
    let revision = 0
    let layoutSnapshot: {
      revision: string
      group_ids: string[]
      master_account_ids: string[]
      ungrouped_account_ids: string[]
      group_account_ids: Record<string, string[]>
    } = {
      revision: String(revision).padStart(64, '0'),
      group_ids: ['group-1', 'group-2'],
      master_account_ids: ['acc-1', 'acc-2'],
      ungrouped_account_ids: ['acc-2'],
      group_account_ids: { 'group-1': ['acc-1'], 'group-2': [] },
    }
    vi.stubGlobal('fetch', vi.fn(async (input: string | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/auth/me') return json({ csrf_token: 'test-csrf' })
      if (url.pathname === '/api/groups') return json({ groups })
      if (url.pathname === '/api/accounts') {
        const byId = new Map(accounts.map((account) => [account.id, account]))
        const orderedAccounts = layoutSnapshot.master_account_ids.map((id) => byId.get(id)).filter((account) => account !== undefined)
        return json({ accounts: orderedAccounts, total: orderedAccounts.length, limit: 200, offset: 0, has_more: false })
      }
      if (url.pathname === '/api/mail/stats') return json({ total_unread: 3, accounts: [{ account_id: 'acc-1', unread_count: 2 }, { account_id: 'acc-2', unread_count: 1 }] })
      if (url.pathname === '/api/sidebar/layout' && (init?.method || 'GET') === 'GET') return json(layoutSnapshot)
      if (url.pathname === '/api/sidebar/layout' && init?.method === 'PUT') {
        layoutCalls += 1
        const layout = JSON.parse(String(init.body)) as {
          expected_revision: string
          group_ids: string[]
          master_account_ids: string[]
          ungrouped_account_ids: string[]
          group_account_ids: Record<string, string[]>
        }
        return new Promise<Response>((resolve) => {
          release = (response) => {
            if (response.status === 204) {
              revision += 1
              layoutSnapshot = { ...layout, revision: String(revision).padStart(64, '0') }
            }
            resolve(response)
          }
        })
      }
      return json({ detail: 'unexpected' }, 404)
    }))
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelectorAll('.tree-account-block[data-drop-list="master"]')).toHaveLength(2))
    const source = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')!
    const target = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    const firstTransfer = createDataTransfer()
    await act(async () => { dispatchDrag(source, 'dragstart', firstTransfer); dispatchDrag(target, 'drop', firstTransfer) })
    await waitFor(() => expect(source.getAttribute('draggable')).toBe('false'))
    const secondTransfer = createDataTransfer()
    const rejectedDrag = new Event('dragstart', { bubbles: true, cancelable: true })
    Object.defineProperty(rejectedDrag, 'dataTransfer', { value: secondTransfer })
    await act(async () => { source.dispatchEvent(rejectedDrag) })
    expect(rejectedDrag.defaultPrevented).toBe(true)
    expect(layoutCalls).toBe(1)
    release(new Response(null, { status: 204 }))
    await waitFor(() => expect(source.getAttribute('draggable')).toBe('true'))
  })

  it('restores the rename input after a failed request and blocks resubmission while pending', async () => {
    let release!: (response: Response) => void
    let attempts = 0
    const calls = mockApi({ renameResponse: () => {
      attempts += 1
      return new Promise<Response>((resolve) => { release = resolve })
    } })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="分组操作 税务归档"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="分组操作 税务归档"]'))
    await click([...container.querySelectorAll('[role="menuitem"]')].find((button) => button.textContent?.includes('重命名')) || null)
    const input = container.querySelector('input[aria-label="重命名分组"]') as HTMLInputElement
    await typeInto(input, 'Renamed')
    await click(container.querySelector('[aria-label="保存分组名称"]'))
    await waitFor(() => expect(input.disabled).toBe(true))
    expect(calls.filter((call) => call.method === 'PATCH')).toHaveLength(1)
    release(json({ detail: 'temporary failure' }, 500))
    await waitFor(() => expect(input.disabled).toBe(false))
    expect(input.value).toBe('Renamed')
    await click(container.querySelector('[aria-label="保存分组名称"]'))
    await waitFor(() => expect(input.disabled).toBe(true))
    expect(attempts).toBe(2)
    expect(calls.filter((call) => call.method === 'PATCH')).toHaveLength(2)
    release(json({ id: 'group-1', name: 'Renamed', color: null, account_count: 1, sort_order: 0 }))
    await waitFor(() => expect(container.querySelector('input[aria-label="重命名分组"]')).toBeNull())
  })

  it('returns focus to the new-group trigger after cancelling creation', async () => {
    mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="新建分组"]')).not.toBeNull())
    const trigger = container.querySelector('[aria-label="新建分组"]') as HTMLButtonElement
    await click(trigger)
    await click(container.querySelector('[aria-label="取消创建"]'))
    await waitFor(() => expect(document.activeElement).toBe(trigger))
  })

  it('closes the group management menu on Escape and restores its trigger focus', async () => {
    mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="分组操作 税务归档"]')).not.toBeNull())
    const trigger = container.querySelector('[aria-label="分组操作 税务归档"]') as HTMLButtonElement
    await click(trigger)
    expect(container.querySelector('[role="menu"]')).not.toBeNull()
    await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    await waitFor(() => {
      expect(container.querySelector('[role="menu"]')).toBeNull()
      expect(document.activeElement).toBe(trigger)
    })
  })

  it('creates a user group and deletes it with confirmation while returning from its active view', async () => {
    const calls = mockApi()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    useMailStore.setState({
      view: { type: 'group', groupId: 'group-1', groupName: '税务归档', category: 'inbox' },
      listFilter: 'unread', selectedKey: 'group-message', selectedIds: ['group-message'],
    })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="新建分组"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="新建分组"]'))
    await typeInto(container.querySelector('input[aria-label="新分组名称"]'), '<自定义>')
    await click(container.querySelector('[aria-label="创建分组"]'))
    await waitFor(() => expect(calls.some((call) => call.url === '/api/groups' && call.method === 'POST')).toBe(true))
    expect(JSON.parse(calls.find((call) => call.url === '/api/groups' && call.method === 'POST')?.body || '{}').name).toBe('<自定义>')
    await waitFor(() => expect(container.querySelector('input[aria-label="新分组名称"]')).toBeNull())
    await waitFor(() => expect(container.querySelector('[data-group-id="group-new"]')?.textContent).toContain('<自定义>'))

    await click(container.querySelector('[aria-label="分组操作 税务归档"]'))
    await click([...container.querySelectorAll('[role="menuitem"]')].find((button) => button.textContent?.includes('删除')) || null)
    await waitFor(() => expect(calls.some((call) => call.url === '/api/groups/group-1' && call.method === 'DELETE')).toBe(true))
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"]')).toBeNull())
    expect(useMailStore.getState().view).toEqual({ type: 'allInbox' })
    expect(useMailStore.getState().listFilter).toBe('all')
    expect(useMailStore.getState().selectedKey).toBeNull()
    expect(useMailStore.getState().selectedIds).toEqual([])
    expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull()
    expect(container.querySelector('[data-group-id="group-1"]')).toBeNull()
  })

  it('shows the renamed group after server data refreshes', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="分组操作 税务归档"]'))
    await click([...container.querySelectorAll('[role="menuitem"]')].find((button) => button.textContent?.includes('重命名')) || null)
    const input = container.querySelector('input[aria-label="重命名分组"]') as HTMLInputElement
    await typeInto(input, '新税务分组')
    await click(container.querySelector('[aria-label="保存分组名称"]'))
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"]')?.textContent).toContain('新税务分组'))
    expect(calls.filter((call) => call.url === '/api/groups' && call.method === 'GET').length).toBeGreaterThanOrEqual(2)
  })

  it('preserves the group and its account when deletion confirmation is cancelled', async () => {
    const calls = mockApi()
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="分组操作 税务归档"]'))
    await click([...container.querySelectorAll('[role="menuitem"]')].find((button) => button.textContent?.includes('删除')) || null)
    expect(calls.some((call) => call.url === '/api/groups/group-1' && call.method === 'DELETE')).toBe(false)
    expect(container.querySelector('[data-group-id="group-1"]')).not.toBeNull()
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    expect(container.querySelector('.tree-account-block[data-drop-list="group:group-1"][data-account-id="acc-1"]')).not.toBeNull()
  })

  it('reports a failed layout save and leaves the queried membership unchanged', async () => {
    const calls = mockApi({ failLayout: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="展开分组 税务归档"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    const source = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')!
    const target = container.querySelector('.tree-account-block[data-drop-list="group:group-1"][data-account-id="acc-1"]')!
    const dataTransfer = createDataTransfer()
    await act(async () => { dispatchDrag(source, 'dragstart', dataTransfer) })
    await act(async () => { dispatchDrag(target, 'drop', dataTransfer) })
    await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toContain('layout failed'))
    expect(calls.filter((call) => call.url === '/api/sidebar/layout' && call.method === 'PUT')).toHaveLength(1)
    expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')).not.toBeNull()
    expect(container.querySelector('.tree-account-block[data-drop-list="group:group-1"][data-account-id="acc-2"]')).toBeNull()
  })

  it('refreshes the layout snapshot and asks for a new action after a stale revision conflict', async () => {
    const calls = mockApi({ staleLayout: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[aria-label="展开分组 税务归档"]')).not.toBeNull())
    await click(container.querySelector('[aria-label="展开分组 税务归档"]'))
    const source = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')!
    const target = container.querySelector('.tree-account-block[data-drop-list="group:group-1"][data-account-id="acc-1"]')!
    const dataTransfer = createDataTransfer()
    await act(async () => { dispatchDrag(source, 'dragstart', dataTransfer) })
    await act(async () => { dispatchDrag(target, 'drop', dataTransfer) })
    await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toContain('已在其他窗口更新'))
    expect(calls.filter((call) => call.url === '/api/sidebar/layout' && call.method === 'GET').length).toBeGreaterThanOrEqual(2)
    expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-2"]')).not.toBeNull()
  })

  it('marks only invalid credentials with a red reauthorization icon and guidance (AC-007)', async () => {
    mockApi({ emptyFoldersAcc1: true, accountHealthAcc1: { credential_state: 'invalid' } })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    expect(account.querySelector('[aria-label="凭据已失效"]')).not.toBeNull()
    expect(account.querySelector('.tree-account-sync-error')).not.toBeNull()
    await click(account.querySelector('.tree-disclosure'))
    await waitFor(() => expect(account.textContent).toContain('凭据已失效，请重新授权或检查账户设置'))
    expect(account.textContent).not.toContain('同步失败')
    expect(account.textContent).not.toContain('未读邮件')
  })

  it('shows a network-retry notice for unreachable connectivity without a credential red mark or settings hint (AC-007)', async () => {
    mockApi({ accountHealthAcc1: { connectivity_state: 'unreachable', last_connectivity_error: 'connection timed out' } })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    expect(account.querySelector('.tree-account-sync-error')).toBeNull()
    await click(account.querySelector('.tree-disclosure'))
    await waitFor(() => expect(account.textContent).toContain('网络连接不可用，系统正在重试'))
    expect(account.textContent).toContain('收件箱')
    expect(account.textContent).not.toContain('请检查账户设置')
  })

  it('clears the red network notice when account.updated invalidates cached accounts after recovery (AC-005)', async () => {
    const healthRef = { current: { connectivity_state: 'unreachable' } }
    mockApi({ healthRef })
    const { container } = await render(<Sidebar />)
    const accountRow = () => container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    await waitFor(() => expect(accountRow()).not.toBeNull())
    await click(accountRow().querySelector('.tree-disclosure'))
    await waitFor(() => expect(accountRow().textContent).toContain('网络连接不可用，系统正在重试'))
    healthRef.current = { connectivity_state: 'connected' }
    const invalidator = createThrottledInvalidator(queryClient, 0)
    await act(async () => {
      invalidator.handleEvent('account.updated', {})
      await new Promise((resolve) => setTimeout(resolve, 10))
    })
    await waitFor(() => expect(accountRow().textContent).not.toContain('网络连接不可用，系统正在重试'))
    expect(accountRow().textContent).toContain('收件箱')
  })

  it('reports a transient degraded connection with retry text but no account alarm (AC-007)', async () => {
    mockApi({ accountHealthAcc1: { connectivity_state: 'degraded' } })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    expect(account.querySelector('.tree-account-sync-error')).toBeNull()
    await click(account.querySelector('.tree-disclosure'))
    await waitFor(() => expect(account.textContent).toContain('网络异常，正在重试'))
    expect(account.textContent).toContain('收件箱')
    expect(account.textContent).not.toContain('请检查账户设置')
  })

  it('keeps a healthy connected account free of alarms and shows the plain empty state (AC-007)', async () => {
    mockApi({ emptyFoldersAcc1: true })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    expect(account.querySelector('.tree-account-sync-error')).toBeNull()
    await click(account.querySelector('.tree-disclosure'))
    await waitFor(() => expect(account.textContent).toContain('暂无文件夹'))
    expect(account.textContent).not.toContain('同步失败')
    expect(account.textContent).not.toContain('重试')
    expect(account.textContent).not.toContain('未读邮件')
  })

  it('does not raise an alarm for a background silent sync (sync_activity=syncing) (AC-007)', async () => {
    mockApi({ accountHealthAcc1: { sync_activity: 'syncing' } })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    expect(account.querySelector('.tree-account-sync-error')).toBeNull()
    await click(account.querySelector('.tree-disclosure'))
    await waitFor(() => expect(account.textContent).toContain('收件箱'))
    expect(account.textContent).not.toContain('同步失败')
    expect(account.textContent).not.toContain('请检查账户设置')
  })

  it('flattens Gmail [Gmail] namespace folders, strips prefixes and presents standard names (p058)', async () => {
    const gmailFolders = [
      { folder_id: 'g-inbox', remote_id: 'INBOX', name: 'INBOX', role: 'inbox', kind: 'container', selectable: true, unread_count: 5, total_count: 10, parent_remote_id: null },
      { folder_id: 'g-root', remote_id: '[Gmail]', name: '[Gmail]', role: 'other', kind: 'container', selectable: false, unread_count: null, total_count: null, parent_remote_id: null },
      { folder_id: 'g-sent', remote_id: '[Gmail]/已发邮件', name: '[Gmail]/已发邮件', role: 'sent', kind: 'view', selectable: true, unread_count: 0, total_count: 5, parent_remote_id: '[Gmail]' },
      { folder_id: 'g-drafts', remote_id: '[Gmail]/草稿', name: '[Gmail]/草稿', role: 'drafts', kind: 'view', selectable: true, unread_count: 0, total_count: 2, parent_remote_id: '[Gmail]' },
      { folder_id: 'g-all', remote_id: '[Gmail]/所有邮件', name: '[Gmail]/所有邮件', role: 'all', kind: 'view', selectable: true, unread_count: 5, total_count: 100, parent_remote_id: '[Gmail]' },
      { folder_id: 'g-starred', remote_id: '[Gmail]/已加星标', name: '[Gmail]/已加星标', role: 'flagged', kind: 'view', selectable: true, unread_count: 0, total_count: 10, parent_remote_id: '[Gmail]' },
      { folder_id: 'g-important', remote_id: '[Gmail]/重要', name: '[Gmail]/重要', role: 'important', kind: 'view', selectable: true, unread_count: 2, total_count: 20, parent_remote_id: '[Gmail]' },
      { folder_id: 'g-notes', remote_id: 'Notes', name: 'Notes', role: 'other', kind: 'container', selectable: true, unread_count: 0, total_count: 1, parent_remote_id: null },
    ]
    mockApi({
      foldersAcc1: gmailFolders,
    })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    await click(account.querySelector('.tree-disclosure'))
    await waitFor(() => expect(account.textContent).toContain('收件箱'))

    const folderRows = [...account.querySelectorAll('.tree-folder-row')]
    const labels = folderRows.map((row) => row.querySelector('.tree-label')?.textContent?.trim())

    // 验证 [Gmail] 不在顶层或任何地方作为容器展示
    expect(labels).not.toContain('[Gmail]')
    // 验证前缀被剥离并显示为标准中文名
    expect(labels).toContain('所有邮件')
    expect(labels).toContain('已加星标')
    expect(labels).toContain('重要邮件')
    expect(labels).toContain('已发送')
    expect(labels).toContain('草稿箱')
    expect(labels).toContain('Notes')
    expect(labels).not.toContain('[Gmail]/所有邮件')
    expect(labels).not.toContain('[Gmail]/已加星标')
    expect(labels).not.toContain('[Gmail]/重要')

    // 验证所有邮件行非 disabled，且为平铺根层级 (padding-left: 48px)
    const allMailRow = folderRows.find((r) => r.querySelector('.tree-label')?.textContent?.trim() === '所有邮件')
    expect(allMailRow).not.toBeNull()
    expect(allMailRow?.hasAttribute('disabled')).toBe(false)
    expect(allMailRow?.getAttribute('style')).toContain('padding-left: 48px')

    // Derived views expose real unread counts; no unknown-count dash.
    for (const [label, count] of [['所有邮件', '5'], ['重要邮件', '2']] as const) {
      const row = folderRows.find((r) => r.querySelector('.tree-label')?.textContent?.trim() === label)
      expect(row?.querySelector('.unread-badge-unknown')).toBeNull()
      expect(row?.querySelector('.unread-badge')?.textContent).toBe(count)
    }
  })

  it('p062: conforms to sidebar action bar ordering and toggles all folder trees with parent linkage', async () => {
    const calls = mockApi({})
    const preferencePatch = vi.fn().mockResolvedValue({})
    configurePreferenceSync({ transport: preferencePatch, onError: vi.fn(), onSuccess: vi.fn() })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"]')).not.toBeNull())

    // 1. Verify group actions ordering: search -> more -> toggle all -> sort
    const groupHead = container.querySelector('[data-group-id="group-1"] .tree-group-heading')!
    const groupButtons = [...groupHead.querySelectorAll<HTMLButtonElement>('button.tree-icon-action')]
    expect(groupButtons).toHaveLength(4)
    expect(groupButtons[0].getAttribute('aria-label')).toContain('搜索分组')
    expect(groupButtons[1].getAttribute('aria-label')).toContain('分组操作')
    expect(groupButtons[2].getAttribute('aria-label')).toContain('全部展开 税务归档 目录')
    expect(groupButtons[3].getAttribute('aria-label')).toContain('恢复分组默认排序 税务归档')

    // 2. Verify master list actions ordering: search -> new group -> toggle all -> sort
    const masterHead = container.querySelector('.tree-section-heading.tree-drop-zone[data-drop-kind="master-list"]')!
    const masterButtons = [...masterHead.querySelectorAll<HTMLButtonElement>('button.tree-icon-action')]
    expect(masterButtons).toHaveLength(4)
    expect(masterButtons[0].getAttribute('aria-label')).toContain('搜索账号列表')
    expect(masterButtons[1].getAttribute('aria-label')).toBe('新建分组')
    expect(masterButtons[2].getAttribute('aria-label')).toBe('全部展开账号列表目录')
    expect(masterButtons[3].getAttribute('aria-label')).toBe('恢复默认排序')

    // 3. Test toggle all folder trees on group: initially collapsed group
    expect(useMailStore.getState().expandedSidebarAccounts).not.toContain('acc-1')
    await click(groupButtons[2]) // Click "全部展开"
    // Parent group should be auto-expanded and acc-1 folder tree expanded
    expect(useMailStore.getState().expandedSidebarGroups).toContain('group-1')
    expect(useMailStore.getState().expandedSidebarAccounts).toContain('acc-1')
    await waitFor(() => expect(preferencePatch).toHaveBeenCalledWith(expect.objectContaining({
      expandedSidebarAccounts: ['acc-1'],
      expandedSidebarGroups: ['group-1'],
    })))

    // Button label switches to "全部折叠"
    await waitFor(() => expect(groupHead.querySelector('button[aria-label="全部折叠 税务归档 目录"]')).not.toBeNull())
    const groupCollapseBtn = groupHead.querySelector<HTMLButtonElement>('button[aria-label="全部折叠 税务归档 目录"]')!
    await click(groupCollapseBtn) // Click "全部折叠"
    // Account folder tree collapsed, but parent group stays expanded
    expect(useMailStore.getState().expandedSidebarAccounts).not.toContain('acc-1')
    expect(useMailStore.getState().expandedSidebarGroups).toContain('group-1')

    // 4. Test group reset order calls saveSidebarLayout
    await click(groupButtons[3])
    expect(calls.some((c) => c.url === '/api/sidebar/layout' && c.method === 'PUT')).toBe(true)
  })

  it('dismisses new group form and group action menu on pointer down outside', async () => {
    mockApi({})
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[data-group-id="group-1"]')).not.toBeNull())

    // 1. Click SB18 (新建分组)
    const newGroupBtn = container.querySelector('[aria-label="新建分组"]') as HTMLButtonElement
    await click(newGroupBtn)
    expect(container.querySelector('.tree-inline-form input[aria-label="新分组名称"]')).not.toBeNull()

    // Dispatch pointerdown outside the form
    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    await waitFor(() => {
      expect(container.querySelector('.tree-inline-form input[aria-label="新分组名称"]')).toBeNull()
    })

    // 2. Click SB22 (分组操作菜单)
    const moreBtn = container.querySelector('[aria-label="分组操作 税务归档"]') as HTMLButtonElement
    await click(moreBtn)
    expect(container.querySelector('.tree-group-menu')).not.toBeNull()

    // Dispatch pointerdown outside the menu
    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    await waitFor(() => {
      expect(container.querySelector('.tree-group-menu')).toBeNull()
    })

    // 3. Start rename and click outside to dismiss
    await click(moreBtn)
    const renameBtn = container.querySelector('.tree-group-menu button') as HTMLButtonElement
    await click(renameBtn)
    expect(container.querySelector('.tree-inline-form input[aria-label="重命名分组"]')).not.toBeNull()

    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    await waitFor(() => {
      expect(container.querySelector('.tree-inline-form input[aria-label="重命名分组"]')).toBeNull()
    })
  })

  it('t092: trusts backend role and selectable orthogonal fields without duplicate system rows', async () => {
    const gmailEnglishFolders = [
      { folder_id: 'g-inbox', remote_id: 'INBOX', name: 'INBOX', role: 'inbox', kind: 'container', selectable: true, unread_count: 1, total_count: 3, parent_remote_id: null },
      { folder_id: 'g-root', remote_id: '[Gmail]', name: '[Gmail]', role: 'other', kind: 'container', selectable: false, unread_count: null, total_count: null, parent_remote_id: null },
      { folder_id: 'g-imp', remote_id: '[Gmail]/Important', name: '[Gmail]/Important', role: 'important', kind: 'view', selectable: true, unread_count: 1, total_count: 4, parent_remote_id: '[Gmail]' },
      { folder_id: 'g-all', remote_id: '[Gmail]/All Mail', name: '[Gmail]/All Mail', role: 'all', kind: 'view', selectable: true, unread_count: 2, total_count: 10, parent_remote_id: '[Gmail]' },
      { folder_id: 'g-custom', remote_id: '[Gmail]/Projects', name: '[Gmail]/Projects', role: 'other', kind: 'container', selectable: true, unread_count: 0, total_count: 1, parent_remote_id: '[Gmail]' },
      { folder_id: 'g-imp-client', remote_id: '[Gmail]/重要客户', name: '[Gmail]/重要客户', role: 'other', kind: 'container', selectable: true, unread_count: 1, total_count: 2, parent_remote_id: '[Gmail]' },
      { folder_id: 'sent-backup', remote_id: 'Sent Backup', name: 'Sent Backup', role: 'other', kind: 'container', selectable: true, unread_count: 0, total_count: 2, parent_remote_id: null },
      { folder_id: 'other-root', remote_id: 'Other', name: '其他容器', role: 'other', kind: 'container', selectable: false, unread_count: null, total_count: null, parent_remote_id: null },
      { folder_id: 'other-leaf', remote_id: 'Other/Sub', name: 'Sub', role: 'other', kind: 'container', selectable: true, unread_count: 1, total_count: 1, parent_remote_id: 'Other' },
      { folder_id: 'arch-parent', remote_id: 'ArchiveParent', name: '归档总览', role: 'archive', kind: 'container', selectable: false, unread_count: null, total_count: null, parent_remote_id: null },
    ]
    mockApi({ foldersAcc1: gmailEnglishFolders })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')).not.toBeNull())
    const account = container.querySelector('.tree-account-block[data-drop-list="master"][data-account-id="acc-1"]')!
    await click(account.querySelector('.tree-disclosure'))
    await waitFor(() => expect(account.textContent).toContain('重要邮件'))

    const rows = [...account.querySelectorAll<HTMLButtonElement>('.tree-folder-row')]
    const labels = rows.map((row) => row.querySelector('.tree-label')?.textContent?.trim())
    expect(labels.filter((label) => label === '重要邮件')).toHaveLength(1)
    expect(labels.filter((label) => label === '所有邮件')).toHaveLength(1)
    expect(labels.filter((label) => label === '已发送')).toHaveLength(0)
    expect(labels).toContain('Projects')
    expect(labels).toContain('重要客户')
    expect(labels).toContain('Sent Backup')
    expect(labels).not.toContain('[Gmail]')
    expect(labels).not.toContain('[Gmail]/Projects')
    expect(labels).not.toContain('[Gmail]/重要客户')

    const nonSelectableRow = rows.find((row) => row.querySelector('.tree-label')?.textContent?.trim() === '其他容器')
    expect(nonSelectableRow).toBeDefined()
    expect(nonSelectableRow?.disabled).toBe(true)
    expect(nonSelectableRow?.querySelector('.unread-badge-unknown')).toBeNull()

    const nonSelectableRoleRow = rows.find((row) => row.querySelector('.tree-label')?.textContent?.trim() === '归档')
    expect(nonSelectableRoleRow).toBeDefined()
    expect(nonSelectableRoleRow?.disabled).toBe(true)
    expect(nonSelectableRoleRow?.querySelector('.unread-badge-unknown')).toBeNull()
  })

  it('keeps both local folders under all accounts with aligned rows, distinct icons and exclusive selection', async () => {
    const calls = mockApi()
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[data-ui="SB12"]')).not.toBeNull())
    const section = container.querySelector('[data-ui="SB12"]')!.closest('.tree-section')!
    const outbox = section.querySelector('[data-ui="SB25"]') as HTMLButtonElement
    const codes = section.querySelector('[data-ui="SB26"]') as HTMLButtonElement
    expect(outbox?.textContent).toContain('本地发件箱')
    expect(codes?.textContent).toContain('验证码')
    expect(container.querySelector('.settings-button')).toBeNull()
    expect(section.querySelectorAll('[data-ui="SB25"]')).toHaveLength(1)
    expect(section.querySelectorAll('[data-ui="SB26"]')).toHaveLength(1)

    const outboxHeading = outbox.closest('.tree-category-heading')!
    const codesHeading = codes.closest('.tree-category-heading')!
    const outboxDisclosure = outboxHeading.querySelector('button.tree-disclosure')!
    const codesDisclosure = codesHeading.querySelector('button.tree-disclosure')!
    expect(outboxDisclosure.getAttribute('aria-label')).toBe('展开 本地发件箱')
    expect(outboxDisclosure.getAttribute('aria-expanded')).toBe('false')
    expect(codesDisclosure.getAttribute('aria-label')).toBe('展开 验证码')
    expect(codesDisclosure.getAttribute('aria-expanded')).toBe('false')
    expect(outboxHeading.querySelector('.tree-disclosure-slot')).toBeNull()
    expect(codesHeading.querySelector('.tree-disclosure-slot')).toBeNull()
    expect(outboxHeading.querySelector('button.tree-disclosure svg')?.getAttribute('class')).toContain('lucide-chevron-right')

    const iconClass = (root: Element) => root.querySelector('svg')?.getAttribute('class') || ''
    const allCategoryIcons = [...section.querySelectorAll('[data-ui="SB13"], [data-ui="SB12"]')].map(iconClass)
    const outboxIcon = iconClass(outbox)
    const codesIcon = iconClass(codes)
    expect(outboxIcon).toContain('lucide-upload')
    expect(codesIcon).toContain('lucide-shield-check')
    expect(outboxIcon).not.toBe(codesIcon)
    expect(allCategoryIcons.every(name => name !== outboxIcon && name !== codesIcon)).toBe(true)
    await waitFor(() => expect(container.querySelector('.tree-groups-section')?.textContent).toContain('税务归档'))
    expect(container.querySelector('.tree-groups-section [data-ui="SB25"], .tree-groups-section [data-ui="SB26"]')).toBeNull()

    await click(outbox)
    expect(useMailStore.getState().outboxOpen).toBe(true)
    expect(useMailStore.getState().codesOpen).toBe(false)
    expect(outboxHeading.classList.contains('active')).toBe(true)
    expect(section.querySelectorAll('.tree-category-heading.active')).toHaveLength(1)

    await click(codes)
    expect(codesHeading.classList.contains('active')).toBe(true)
    expect(outboxHeading.classList.contains('active')).toBe(false)
    expect(section.querySelectorAll('.tree-category-heading.active')).toHaveLength(1)

    await click(section.querySelector('[data-ui="SB13"][aria-label="所有收件箱"]'))
    expect(useMailStore.getState().codesOpen).toBe(false)
    expect(useMailStore.getState().outboxOpen).toBe(false)
    expect(section.querySelectorAll('.tree-category-heading.active')).toHaveLength(1)

    await click(container.querySelector('[data-ui="SB12"]'))
    expect(section.querySelector('[data-ui="SB25"]')).toBeNull()
    expect(section.querySelector('[data-ui="SB26"]')).toBeNull()
    expect(calls.some(call => call.method !== 'GET')).toBe(false)
  })

  it('expands local folders by enabled account with exclusive filtering and persisted state', async () => {
    mockApi()
    const preferencePatch = vi.fn().mockResolvedValue({})
    configurePreferenceSync({ transport: preferencePatch, onError: vi.fn(), onSuccess: vi.fn() })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(container.querySelector('[data-ui="SB12"]')).not.toBeNull())
    const section = container.querySelector('[data-ui="SB12"]')!.closest('.tree-section')!
    const outboxHeading = section.querySelector('[data-ui="SB25"]')!.closest('.tree-category-heading')!
    const codesHeading = section.querySelector('[data-ui="SB26"]')!.closest('.tree-category-heading')!
    const outboxDisclosure = outboxHeading.querySelector('button.tree-disclosure') as HTMLButtonElement
    const codesDisclosure = codesHeading.querySelector('button.tree-disclosure') as HTMLButtonElement

    await click(outboxDisclosure)
    expect(useMailStore.getState().expandedSidebarCategories).toEqual(['local:outbox'])
    expect(outboxDisclosure.getAttribute('aria-expanded')).toBe('true')
    expect(outboxDisclosure.getAttribute('aria-label')).toBe('折叠 本地发件箱')
    expect(useMailStore.getState().outboxOpen).toBe(false)
    expect(useMailStore.getState().codesOpen).toBe(false)
    const outboxBlock = outboxHeading.parentElement!
    const outboxAccounts = [...outboxBlock.querySelectorAll<HTMLButtonElement>('.tree-category-account')]
    expect(new Set(outboxAccounts.map(node => node.title))).toEqual(new Set(['finance@z.example', 'notes@a.example']))
    expect(outboxBlock.querySelectorAll('.tree-category-account .account-dot')).toHaveLength(2)
    expect(codesHeading.parentElement!.querySelectorAll('.tree-category-account')).toHaveLength(0)

    await click(codesDisclosure)
    expect(useMailStore.getState().expandedSidebarCategories).toEqual(['local:outbox', 'local:codes'])
    await waitFor(() => expect(preferencePatch).toHaveBeenCalledWith(expect.objectContaining({
      expandedSidebarCategories: ['local:outbox', 'local:codes'],
    })))

    const outboxAcc1 = outboxAccounts.find(node => node.title === 'finance@z.example')!
    await click(outboxAcc1)
    expect(useMailStore.getState().outboxOpen).toBe(true)
    expect(useMailStore.getState().outboxAccountId).toBe('acc-1')
    expect(useMailStore.getState().codesOpen).toBe(false)
    expect(useMailStore.getState().codesAccountId).toBeUndefined()
    expect(outboxAcc1.classList.contains('active')).toBe(true)
    expect(outboxHeading.classList.contains('active')).toBe(false)

    const codesAccounts = [...codesHeading.parentElement!.querySelectorAll<HTMLButtonElement>('.tree-category-account')]
    const codesAcc2 = codesAccounts.find(node => node.title === 'notes@a.example')!
    await click(codesAcc2)
    expect(useMailStore.getState().codesOpen).toBe(true)
    expect(useMailStore.getState().codesAccountId).toBe('acc-2')
    expect(useMailStore.getState().outboxOpen).toBe(false)
    expect(useMailStore.getState().outboxAccountId).toBeUndefined()
    expect(codesAcc2.classList.contains('active')).toBe(true)
    expect(outboxAcc1.classList.contains('active')).toBe(false)

    await click(section.querySelector('[data-ui="SB25"]')!)
    expect(useMailStore.getState().outboxOpen).toBe(true)
    expect(useMailStore.getState().outboxAccountId).toBeUndefined()
    expect(outboxHeading.classList.contains('active')).toBe(true)
  })

  it('hides disabled accounts from local folders and clears disabled local filters', async () => {
    mockApi({ disabledAcc2: true })
    useMailStore.setState({ outboxOpen: true, outboxAccountId: 'acc-2' })
    const { container } = await render(<Sidebar />)
    await waitFor(() => expect(useMailStore.getState().outboxOpen).toBe(false))
    expect(useMailStore.getState().outboxAccountId).toBeUndefined()
    expect(useMailStore.getState().view).toEqual({ type: 'allInbox' })

    const outboxHeading = container.querySelector('[data-ui="SB25"]')!.closest('.tree-category-heading')!
    await click(outboxHeading.querySelector('button.tree-disclosure')!)
    const accounts = [...outboxHeading.parentElement!.querySelectorAll<HTMLButtonElement>('.tree-category-account')]
    expect(accounts.map(node => node.title)).toEqual(['finance@z.example'])
  })
})
