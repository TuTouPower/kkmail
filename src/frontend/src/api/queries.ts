import { QueryClient } from '@tanstack/react-query'
import { api, type AccountSummary } from './client'
import { logDiagnostic } from '../lib/diagnostics'
import { mailKey } from '../lib/mailKey'
import { postMailCoreMessageFlag, postMailCoreMessageRead } from './mailCore'
import { MUTATION_BATCH_SIZE, mutationLimiter } from '../lib/batch'
import { useMailStore } from '../store/mailStore'
export interface GroupItem {
  id: string
  name: string
  color?: string
  account_count?: number
  sort_order?: number
}
export interface MailItem {
  codes?: string[]
  matchContext?: string
  id: string
  subject: string
  from: string
  to?: string
  date?: string | null
  is_read: boolean | null
  is_flagged: boolean | null
  has_attachments: boolean | null
  body_preview?: string
  folder?: string
  accountEmail: string
  accountId?: string
  locations?: Array<{ folder_id: string; role: string }>
}
export interface MailDetail {
  recipientAlias?: string | null
  codes?: string[]
  id?: string
  subject?: string
  from?: string
  fromAddress?: string
  fromName?: string | null
  to?: string
  cc?: string
  toAddresses?: Array<{ name: string | null; address: string | null; text?: string | null }>
  ccAddresses?: Array<{ name: string | null; address: string | null; text?: string | null }>
  date?: string | null
  body?: string
  body_type?: 'html' | 'text'
  parse_error?: string | null
  color_scheme_hint?: string | null
  is_archived?: boolean | null
  archive_state?: string | null
  archive_has_error?: boolean
  remote_images_allowed?: boolean
  remote_images_message_allowed?: boolean
  remote_images_sender_allowed?: boolean
  can_allow_sender?: boolean
  remote_images?: Array<{
    url: string
    proxy_url: string
  }>
  attachments?: Array<{
    id?: string
    name?: string
    size?: number
    contentType?: string
    is_inline?: boolean
    content_id?: string | null
    preview_url?: string | null
  }>
  has_attachments?: boolean | null
}
export const MAIL_STALE_TIME_MS = 5 * 60_000
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: MAIL_STALE_TIME_MS,
      gcTime: 30 * 60_000,
      refetchOnWindowFocus: false,
      // Intentionally no global placeholderData — detail queries must not show the previous message.
    },
  },
})
export function isMailListQueryKey(key: unknown): boolean {
  return Array.isArray(key) && key.length >= 2 && key[0] === 'mail-core' && (key[1] === 'inbox' || key[1] === 'search')
}
export const ALL_ACCOUNTS = '__all__' as const
export function accountScope(accountId?: string | null): string {
  const id = typeof accountId === 'string' ? accountId.trim() : ''
  return id || ALL_ACCOUNTS
}
export const queryKeys = {
  groups: ['groups'] as const,
  accounts: ['accounts'] as const,
  sidebarLayout: ['sidebar-layout'] as const,
  settings: ['settings'] as const,
  outgoing: ['outgoing'] as const,
  outgoingAccount: (accountId: string) => ['outgoing', 'account', accountId] as const,
  verificationCodes: ['mail-core', 'verification-codes'] as const,
  verificationCodesAccount: (accountId: string) =>
    ['mail-core', 'verification-codes', 'account', accountId] as const,
  stats: ['mail-core', 'stats'] as const,
  statsForAccounts: (accountIds: readonly string[]) =>
    ['mail-core', 'stats', [...accountIds].sort().join(',')] as const,
  inbox: (
    accountId: string = ALL_ACCOUNTS,
    filter?: string,
    folderRole: string = 'inbox',
    sortOrder: string = 'desc',
    folderId?: string | null,
    groupId?: string | null,
  ) => {
    const scope = groupId ? `group:${groupId}` : accountScope(accountId)
    const folderPart = folderId ? `folder:${folderId}` : null
    const rolePart = !folderId && folderRole !== 'inbox' ? `role:${folderRole}` : null
    const filterPart = filter && filter !== 'all' ? filter : null
    const sortPart = sortOrder && sortOrder !== 'desc' ? `sort:${sortOrder}` : null
    const key: string[] = ['mail-core', 'inbox', scope]
    if (folderPart) key.push(folderPart)
    if (rolePart) key.push(rolePart)
    if (filterPart) key.push(filterPart)
    if (sortPart) key.push(sortPart)
    return key as unknown as readonly string[]
  },
  search: (
    q: string,
    accountId: string = ALL_ACCOUNTS,
    groupId?: string | null,
    folderId?: string | null,
    folderRole: string = 'inbox',
    filter?: string,
  ) => {
    const key: string[] = ['mail-core', 'search', groupId ? `group:${groupId}` : accountScope(accountId)]
    if (folderId) key.push(`folder:${folderId}`)
    else if (folderRole && folderRole !== 'inbox') key.push(`role:${folderRole}`)
    if (filter && filter !== 'all') key.push(filter)
    key.push(q)
    return key as unknown as readonly string[]
  },
}
export function resetGroupMailQueries(groupId?: string): Promise<void[]> {
  const scope = groupId ? `group:${groupId}` : null
  const matchesGroupScope = (query: { queryKey: readonly unknown[] }) => {
    const queryScope = query.queryKey[2]
    return typeof queryScope === 'string' && queryScope.startsWith('group:') && (!scope || queryScope === scope)
  }
  return Promise.all([
    queryClient.resetQueries({ queryKey: ['mail-core', 'inbox'], predicate: matchesGroupScope }),
    queryClient.resetQueries({ queryKey: ['mail-core', 'search'], predicate: matchesGroupScope }),
  ])
}
export function resetMailListQueries(): Promise<void[]> {
  return Promise.all([ queryClient.resetQueries({ queryKey: ['mail-core', 'inbox'] }), queryClient.resetQueries({ queryKey: ['mail-core', 'search'] }), ])
}
export async function fetchGroups(): Promise<GroupItem[]> {
  const res = await api.getGroups()
  return res.groups.map((g) => ({ id: String(g.id), name: g.name, color: g.color ?? undefined, account_count: g.account_count, sort_order: g.sort_order, }))
}
const ACCOUNT_PAGE_SIZE = 200
const ACCOUNT_MAX_PAGES = 50
export async function fetchAccounts(): Promise<AccountSummary[]> {
  const all: AccountSummary[] = []
  let offset = 0
  for (let page = 0; page < ACCOUNT_MAX_PAGES; page += 1) {
    const res = await api.getAccounts({ limit: ACCOUNT_PAGE_SIZE, offset })
    if (!Number.isSafeInteger(res.total) || res.total <0) { throw new Error('Account pagination returned an invalid total') }
    if (res.offset !== offset) { throw new Error('Account pagination returned an unexpected offset') }
    all.push(...res.accounts)
    if (all.length >= res.total) return all.slice(0, res.total)
    if (!res.has_more) return all
    if (!res.accounts.length) throw new Error('Account pagination returned an empty page while more accounts remain')
    const nextOffset = offset + res.accounts.length
    if (!Number.isSafeInteger(nextOffset) || nextOffset <= offset) { throw new Error('Account pagination offset did not advance') }
    offset = nextOffset
  }
  logDiagnostic('warn', 'api', 'Account pagination exceeded the page cap; returning the accounts collected so far', { pages: ACCOUNT_MAX_PAGES, collected: all.length, })
  return all
}
function extractItemsFromCache(data: unknown): MailItem[] {
  const isValidMailItem = (item: unknown): item is MailItem => Boolean(item && typeof item === 'object' && typeof (item as MailItem).id === 'string' && (item as MailItem).id.trim())
  if (Array.isArray(data)) return data.filter(isValidMailItem)
  if (data && typeof data === 'object' && 'pages' in data && Array.isArray((data as { pages: unknown[] }).pages)) {
    const pages = (data as { pages: unknown[] }).pages
    const all: MailItem[] = []
    for (const p of pages) {
      if (Array.isArray(p)) {
        all.push(...p.filter(isValidMailItem))
      } else if (p && typeof p === 'object' && 'items' in p && Array.isArray((p as { items: unknown[] }).items)) { all.push(...(p as { items: unknown[] }).items.filter(isValidMailItem)) }
    }
    return all
  }
  if (data && typeof data === 'object' && 'items' in data && Array.isArray((data as { items: unknown[] }).items)) { return (data as { items: unknown[] }).items.filter(isValidMailItem) }
  return []
}
function updateItemsInCache(data: unknown, updater: (items: MailItem[]) => MailItem[]): unknown {
  const isValidMailItem = (item: unknown): item is MailItem => Boolean(item && typeof item === 'object' && typeof (item as MailItem).id === 'string' && (item as MailItem).id.trim())
  if (Array.isArray(data)) {
    if (data.length > 0 && !data.every(isValidMailItem)) return data
    return updater(data as MailItem[])
  }
  if (data && typeof data === 'object' && 'pages' in data && Array.isArray((data as { pages: unknown[] }).pages)) {
    const inf = data as { pages: unknown[]; pageParams: unknown[] }
    const newPages = inf.pages.map((p) => {
      if (Array.isArray(p)) {
        if (p.length > 0 && !p.every(isValidMailItem)) return p
        return updater(p as MailItem[])
      }
      if (p && typeof p === 'object' && 'items' in p && Array.isArray((p as { items: unknown[] }).items)) {
        const pageObj = p as { items: unknown[]; [key: string]: unknown }
        if (pageObj.items.length > 0 && !pageObj.items.every(isValidMailItem)) return p
        return { ...pageObj, items: updater(pageObj.items as MailItem[]), }
      }
      return p
    })
    return { ...inf, pages: newPages }
  }
  if (data && typeof data === 'object' && 'items' in data && Array.isArray((data as { items: unknown[] }).items)) {
    const page = data as { items: unknown[]; [key: string]: unknown }
    if (page.items.length > 0 && !page.items.every(isValidMailItem)) return data
    return { ...page, items: updater(page.items as MailItem[]) }
  }
  return data
}
function orderedMailListQueries() {
  let currentScope: string | undefined
  try {
    const view = useMailStore.getState().view
    if (view.type === 'group' && view.groupId) {
      currentScope = `group:${view.groupId}`
    } else if (view.type === 'account' && view.accountId) {
      currentScope = accountScope(view.accountId)
    } else if (view.type === 'folder' && view.accountId) {
      currentScope = accountScope(view.accountId)
    } else if (view.type === 'favorite' && view.accountId) { currentScope = accountScope(view.accountId) } else { currentScope = ALL_ACCOUNTS }
  } catch {
    /* ignore if outside react/store */
  }
  const queries = queryClient.getQueryCache().findAll({ predicate: (query) => isMailListQueryKey(query.queryKey) })
  return [...queries].sort((a, b) => {
    const aCurrent = currentScope ? a.queryKey.includes(currentScope) : false
    const bCurrent = currentScope ? b.queryKey.includes(currentScope) : false
    if (aCurrent && !bCurrent) return -1
    if (!aCurrent && bCurrent) return 1
    return (b.state.dataUpdatedAt || 0) - (a.state.dataUpdatedAt || 0)
  })
}
function buildCachedMailIndex(): Map<string, MailItem> {
  const index = new Map<string, MailItem>()
  for (const query of orderedMailListQueries()) {
    for (const mail of extractItemsFromCache(query.state.data)) {
      const key = mailKey(mail)
      if (!index.has(key)) index.set(key, mail)
    }
  }
  return index
}
export function findCachedMail(key: string | null): MailItem | undefined {
  if (!key) return undefined
  for (const q of orderedMailListQueries()) {
    const items = extractItemsFromCache(q.state.data)
    const hit = items.find((m) => m && typeof m.id === 'string' && m.id.trim() && mailKey(m) === key)
    if (hit) return hit
  }
  return undefined
}
export function adjacentCachedMailIds(key: string | null): string[] {
  if (!key) return []
  for (const q of orderedMailListQueries()) {
    const items = extractItemsFromCache(q.state.data)
    const idx = items.findIndex((m) => m && typeof m.id === 'string' && m.id.trim() && mailKey(m) === key)
    if (idx >= 0) {
      const neighbors = [items[idx - 1]?.id, items[idx + 1]?.id].filter((id): id is string => Boolean(id && id.trim()))
      return [...new Set(neighbors)]
    }
  }
  return []
}
function patchCachedMail(keys: Iterable<string>, patch: Partial<MailItem>) {
  const wanted = new Set(keys)
  queryClient.setQueriesData({ predicate: (query) => isMailListQueryKey(query.queryKey) }, (oldData) =>
    updateItemsInCache(oldData, (list) =>
      list.map((m) => (m && typeof m.id === 'string' && m.id.trim() && wanted.has(mailKey(m)) ? { ...m, ...patch } : m)),
    ),
  )
}
export function patchCachedMailByIds(ids: Iterable<string>, patch: Partial<MailItem>) {
  const wanted = new Set(ids)
  if (!wanted.size) return
  if (patch.is_read !== undefined) {
    for (const item of buildCachedMailIndex().values()) {
      if (wanted.has(item.id) && item.is_read !== patch.is_read) { updateCachedReadStatistics(item, item.is_read, patch.is_read) }
    }
  }
  queryClient.setQueriesData({ predicate: (query) => isMailListQueryKey(query.queryKey) }, (oldData) =>
    updateItemsInCache(oldData, (list) =>
      list.map((m) => (m && typeof m.id === 'string' && wanted.has(m.id) ? { ...m, ...patch } : m)),
    ),
  )
}
function readStatesForKeys(keys: Iterable<string>): Map<string, Array<MailItem['is_read']>> {
  const wanted = new Set(keys)
  const states = new Map<string, Array<MailItem['is_read']>>()
  for (const query of queryClient.getQueryCache().findAll({ predicate: (item) => isMailListQueryKey(item.queryKey) })) {
    for (const mail of extractItemsFromCache(query.state.data)) {
      const key = mailKey(mail)
      if (!wanted.has(key)) continue
      const values = states.get(key) || []
      values.push(mail.is_read)
      states.set(key, values)
    }
  }
  return states
}
export function removeCachedMail(keys: Iterable<string>) {
  const gone = new Set(keys)
  queryClient.setQueriesData({ predicate: (query) => isMailListQueryKey(query.queryKey) }, (oldData) =>
    updateItemsInCache(oldData, (list) => list.filter((m) => !m || typeof m.id !== 'string' || !m.id.trim() || !gone.has(mailKey(m)))),
  )
}
export function removeCachedMailByIds(ids: Iterable<string>) {
  const gone = new Set(ids)
  if (!gone.size) return
  queryClient.setQueriesData({ predicate: (query) => isMailListQueryKey(query.queryKey) }, (oldData) =>
    updateItemsInCache(oldData, (list) => list.filter((m) => !m || typeof m.id !== 'string' || !gone.has(m.id))),
  )
}
export function setCachedReadState(keys: Iterable<string>, isRead: boolean) {
  setReadStateCache(keys, isRead, true)
}
type ReadStatus = MailItem['is_read']
type CachedGlobalStats = { total_unread: number | null; accounts: Array<{ account_id: string; unread_count: number | null }> }
const readOperationRevisions = new Map<string, number>()
const pendingReadRequests = new Map<string, Promise<void>>()
let pendingReadMutationCount = 0
let readPreparationTail: Promise<void> = Promise.resolve()
let deferredListInvalidation = false
let deferredStatsInvalidation = false
let readRefreshInFlight = false
let readRefreshPromise: Promise<void> | null = null
let activeSingleReadCount = 0
let singleReadDrain: Promise<void> | null = null
let resolveSingleReadDrain: (() => void) | null = null
let bulkReadRequested = false
let bulkReadInFlight = false
let bulkReadGate: Promise<void> | null = null
let resolveBulkReadGate: (() => void) | null = null
function readStateDelta(previous: ReadStatus, next: ReadStatus): number {
  if (previous === false && next) return -1
  if (previous === true && !next) return 1
  return 0
}
function incrementKnownUnread(value: number | null | undefined, delta: number): number | null | undefined {
  return typeof value === 'number' ? Math.max(0, value + delta) : value
}
function updateCachedReadStatistics(item: MailItem, previous: ReadStatus, next: ReadStatus) {
  const delta = readStateDelta(previous, next)
  if (!delta || !item.accountId) return
  const enabledAndGroup = queryClient.getQueryData<AccountSummary[]>(queryKeys.accounts)?.find((account) => account.id === item.accountId)
  const accountEnabled = enabledAndGroup?.sync_enabled !== false
  const locations = item.locations || []
  const inboxLocations = locations.filter((location) => location.role === 'inbox').length
  if (accountEnabled && inboxLocations) {
    queryClient.setQueriesData<CachedGlobalStats>({ queryKey: queryKeys.stats }, (old) => {
      if (!old) return old
      const target = old.accounts.find((entry) => entry.account_id === item.accountId)
      if (!target || typeof target.unread_count !== 'number') return old
      const accounts = old.accounts.map((entry) =>
        entry.account_id === item.accountId
          ? { ...entry, unread_count: Math.max(0, target.unread_count! + delta * inboxLocations) }
          : entry,
      )
      return {
        ...old,
        total_unread: incrementKnownUnread(old.total_unread, delta * inboxLocations) ?? null,
        accounts,
      }
    })
  }
  const scopes = [`account:${item.accountId}`]
  if (accountEnabled) {
    scopes.unshift('all')
    if (enabledAndGroup?.group_id) scopes.push(`group:${enabledAndGroup.group_id}`)
  }
  for (const location of locations) {
    for (const scope of scopes) {
      for (const folderId of ['', location.folder_id]) {
        const key = ['mail-core', 'folder-stats', scope, location.role, folderId] as const
        queryClient.setQueryData<{ total: number | null; unread: number | null }>(key, (old) => {
          if (!old) return old
          const unread = incrementKnownUnread(old.unread, delta)
          return unread === old.unread ? old : { ...old, unread: unread ?? null }
        })
      }
    }
  }
  queryClient.setQueryData<Array<{ folder_id: string; role: string; unread_count: number | null }>>(
    ['mail-core', 'account-folders', item.accountId],
    (old) => {
      if (!old) return old
      let changed = false
      const folders = old.map((folder) => {
        const locationCount = locations.filter((location) => location.folder_id === folder.folder_id).length
        if (!locationCount || typeof folder.unread_count !== 'number') return folder
        changed = true
        return { ...folder, unread_count: Math.max(0, folder.unread_count + delta * locationCount) }
      })
      return changed ? folders : old
    },
  )
}
function setReadStateCache(keys: Iterable<string>, isRead: ReadStatus, advanceRevision: boolean, knownItems?: MailItem[]) {
  const wanted = new Set(keys)
  const cached = knownItems ? new Map(knownItems.map((item) => [mailKey(item), item])) : buildCachedMailIndex()
  for (const key of wanted) {
    const item = cached.get(key)
    if (item && item.is_read !== isRead) updateCachedReadStatistics(item, item.is_read, isRead)
    if (advanceRevision && (pendingReadRequests.has(key) || readOperationRevisions.has(key))) { readOperationRevisions.set(key, (readOperationRevisions.get(key) || 0) + 1) }
  }
  patchCachedMail(wanted, { is_read: isRead })
}
export function applyCachedReadStateWithRollback(keys: Iterable<string>, nextRead: boolean, previousRead: boolean): (() => void) & { commit: () => void } {
  const wanted = [...new Set(keys)]
  const revisions = new Map<string, number>()
  for (const key of wanted) {
    const revision = (readOperationRevisions.get(key) || 0) + 1
    readOperationRevisions.set(key, revision)
    revisions.set(key, revision)
  }
  if (wanted.length) setReadStateCache(wanted, nextRead, false)
  let settled = false
  const rollback = (() => {
    if (settled) return
    settled = true
    for (const key of wanted) {
      if (readOperationRevisions.get(key) !== revisions.get(key)) continue
      const states = readStatesForKeys([key]).get(key) || []
      if (!states.length || states.some((state) => state !== nextRead)) continue
      setReadStateCache([key], previousRead, false)
      if (!pendingReadRequests.has(key) && readOperationRevisions.get(key) === revisions.get(key)) { readOperationRevisions.delete(key) }
    }
  }) as (() => void) & { commit: () => void }
  rollback.commit = () => {
    if (settled) return
    settled = true
    for (const key of wanted) {
      if (!pendingReadRequests.has(key) && readOperationRevisions.get(key) === revisions.get(key)) { readOperationRevisions.delete(key) }
    }
  }
  return rollback
}
function invalidateMailListsNow(client: typeof queryClient = queryClient): Promise<void> {
  return client.invalidateQueries({ predicate: (query) => isMailListQueryKey(query.queryKey) })
}
function invalidateMailStatsNow(client: typeof queryClient = queryClient): Promise<void> {
  return client.invalidateQueries({
    predicate: (query) => Array.isArray(query.queryKey)
      && query.queryKey[0] === 'mail-core'
      && (query.queryKey[1] === 'stats' || query.queryKey[1] === 'folder-stats' || query.queryKey[1] === 'account-folders'),
  })
}
function hasMailRefreshInFlight(): boolean {
  if (readRefreshInFlight) return true
  return queryClient.getQueryCache().getAll().some((query) => {
    if (query.state.fetchStatus !== 'fetching') return false
    const key = query.queryKey
    return isMailListQueryKey(key) || (key[0] === 'mail-core' && ['stats', 'folder-stats', 'account-folders'].includes(String(key[1])))
  })
}
export function invalidateMailListQueries(client: typeof queryClient = queryClient): Promise<void> {
  if (pendingReadMutationCount > 0 || bulkReadRequested || bulkReadInFlight || readRefreshInFlight) {
    deferredListInvalidation = true
    return Promise.resolve()
  }
  return invalidateMailListsNow(client)
}
export function invalidateMailStatsQueries(client: typeof queryClient = queryClient): Promise<void> {
  if (pendingReadMutationCount > 0 || bulkReadRequested || bulkReadInFlight || readRefreshInFlight) {
    deferredStatsInvalidation = true
    return Promise.resolve()
  }
  return invalidateMailStatsNow(client)
}
async function drainDeferredReadRefresh(): Promise<void> {
  while (true) {
    if (readRefreshPromise) {
      await readRefreshPromise
      continue
    }
    if (pendingReadMutationCount > 0 || (!deferredListInvalidation && !deferredStatsInvalidation)) return
    readRefreshInFlight = true
    const refresh = (async () => {
      while (pendingReadMutationCount === 0 && (deferredListInvalidation || deferredStatsInvalidation)) {
        const invalidateLists = deferredListInvalidation
        const invalidateStats = deferredStatsInvalidation
        deferredListInvalidation = false
        deferredStatsInvalidation = false
        await Promise.all([
          invalidateLists ? Promise.resolve().then(() => invalidateMailListsNow()) : Promise.resolve(),
          invalidateStats ? Promise.resolve().then(() => invalidateMailStatsNow()) : Promise.resolve(),
        ].map((pending) => pending.catch(() => {})))
      }
    })()
    readRefreshPromise = refresh
    try {
      await refresh
    } finally {
      if (readRefreshPromise === refresh) {
        readRefreshPromise = null
        readRefreshInFlight = false
      }
    }
  }
}
async function finishReadMutation(): Promise<void> {
  pendingReadMutationCount = Math.max(0, pendingReadMutationCount - 1)
  await drainDeferredReadRefresh()
}
function acquireSingleReadMutation(): Promise<() => Promise<void>> | (() => Promise<void>) {
  if (bulkReadRequested || bulkReadInFlight) { return (bulkReadGate || Promise.resolve()).then(() => acquireSingleReadMutation()) }
  activeSingleReadCount += 1
  pendingReadMutationCount += 1
  let released = false
  return async () => {
    if (released) return
    released = true
    activeSingleReadCount = Math.max(0, activeSingleReadCount - 1)
    if (activeSingleReadCount === 0 && singleReadDrain) {
      const resolve = resolveSingleReadDrain
      singleReadDrain = null
      resolveSingleReadDrain = null
      resolve?.()
    }
    pendingReadMutationCount = Math.max(0, pendingReadMutationCount - 1)
    await drainDeferredReadRefresh()
  }
}
export async function beginReadMutation(): Promise<() => Promise<void>> {
  while (bulkReadRequested || bulkReadInFlight) {
    await (bulkReadGate || Promise.resolve())
  }
  bulkReadRequested = true
  pendingReadMutationCount += 1
  bulkReadGate = new Promise<void>((resolve) => { resolveBulkReadGate = resolve })
  try {
    await readPreparationTail
    if (activeSingleReadCount > 0) { if (!singleReadDrain) { singleReadDrain = new Promise<void>((resolve) => { resolveSingleReadDrain = resolve }) } await singleReadDrain }
    bulkReadInFlight = true
    bulkReadRequested = false
  } catch (error) {
    bulkReadRequested = false
    const resolve = resolveBulkReadGate
    bulkReadGate = null
    resolveBulkReadGate = null
    resolve?.()
    await finishReadMutation()
    throw error
  }
  let finished = false
  return async () => {
    if (finished) return
    finished = true
    await finishReadMutation()
    bulkReadInFlight = false
    const resolve = resolveBulkReadGate
    bulkReadGate = null
    resolveBulkReadGate = null
    resolve?.()
  }
}
async function postReadInOrder(item: MailItem, nextRead: boolean): Promise<void> {
  const key = mailKey(item)
  const previous = pendingReadRequests.get(key)
  const request = (previous ? previous.catch(() => {}) : Promise.resolve()).then(async () => {
    const result = await mutationLimiter.run(() => postMailCoreMessageRead(item.id, nextRead))
    if (result.success === false) throw new Error('服务器未接受已读状态更新')
  })
  pendingReadRequests.set(key, request)
  try {
    await request
  } finally {
    if (pendingReadRequests.get(key) === request) pendingReadRequests.delete(key)
  }
}
async function rollbackReadTargets(items: Array<MailItem & { key: string }>, nextRead: boolean, revisions: Map<string, number>): Promise<boolean> {
  let shouldInvalidate = false
  for (const item of items) {
    const currentStates = readStatesForKeys([item.key]).get(item.key) || []
    if (readOperationRevisions.get(item.key) === revisions.get(item.key)
        && currentStates.length > 0
        && currentStates.every((state) => state === nextRead)) {
      setReadStateCache([item.key], item.is_read, true)
    } else {
      shouldInvalidate = true
    }
  }
  return shouldInvalidate
}
export async function setReadOptimistic(items: MailItem[], nextRead: boolean, deferRefresh = false, failuresOut?: MailItem[]) {
  const validItems = new Map<string, MailItem>()
  for (const item of items) {
    if (!item || typeof item.id !== 'string' || !item.id.trim()) continue
    const key = mailKey(item)
    if (!validItems.has(key)) validItems.set(key, item)
  }
  if (!validItems.size) return
  if (pendingReadMutationCount === 0 && !bulkReadRequested && !bulkReadInFlight && hasMailRefreshInFlight()) {
    const cachedMailIndex = buildCachedMailIndex()
    const allAlreadyInState = [...validItems.entries()].every(([key, item]) => (cachedMailIndex.get(key) || item).is_read === nextRead,)
    if (allAlreadyInState) return
  }
  const releaseSingleReadMutation = await acquireSingleReadMutation()
  let targets: Array<MailItem & { key: string }> = []
  const revisions = new Map<string, number>()
  const preparation = readPreparationTail.catch(() => {}).then(async () => {
    if (readRefreshInFlight) {
      deferredListInvalidation = true
      deferredStatsInvalidation = true
    }
    await queryClient.cancelQueries({
      predicate: (query) => isMailListQueryKey(query.queryKey)
        || (query.queryKey[0] === 'mail-core' && ['stats', 'folder-stats', 'account-folders'].includes(String(query.queryKey[1]))),
    })
    const cachedMailIndex = buildCachedMailIndex()
    targets = [...validItems.entries()].map(([key, item]) => {
      const cached = cachedMailIndex.get(key)
      return cached ? { ...item, ...cached, is_read: cached.is_read, key } : { ...item, key }
    }).filter((item) => item.is_read !== nextRead)
    for (const target of targets) {
      const revision = (readOperationRevisions.get(target.key) || 0) + 1
      readOperationRevisions.set(target.key, revision)
      revisions.set(target.key, revision)
    }
    if (targets.length) setReadStateCache(targets.map((item) => item.key), nextRead, false, targets)
  })
  readPreparationTail = preparation.then(() => {}, () => {})
  try {
    await preparation
    if (!targets.length) return
    if (failuresOut) {
      // Register every per-message intent synchronously in original order; the shared limiter caps network concurrency.
      const results = await Promise.allSettled(targets.map((item) => postReadInOrder(item, nextRead)))
      const failedItems = targets.filter((_, index) => results[index].status === 'rejected')
      failuresOut.push(...failedItems)
      if (await rollbackReadTargets(failedItems, nextRead, revisions)) await invalidateMailListQueries()
      if (!deferRefresh) await invalidateMailStatsQueries()
      return
    }
    for (let start = 0; start < targets.length; start += MUTATION_BATCH_SIZE) {
      const batch = targets.slice(start, start + MUTATION_BATCH_SIZE)
      const results = await Promise.allSettled(batch.map((item) => postReadInOrder(item, nextRead)))
      const failed: string[] = []
      const failedItems: Array<typeof targets[number]> = []
      results.forEach((result, index) => {
        if (result.status === 'rejected') {
          failedItems.push(batch[index])
          const reason = result.reason as { message?: unknown } | undefined
          failed.push(typeof reason?.message === 'string' ? reason.message : String(result.reason))
        }
      })
      if (failed.length) {
        const rollbackItems = [...failedItems, ...targets.slice(start + batch.length)]
        if (await rollbackReadTargets(rollbackItems, nextRead, revisions)) await invalidateMailListQueries()
        if (!deferRefresh) await invalidateMailStatsQueries()
        throw new Error(failed.join('；'))
      }
    }
    if (!deferRefresh) await invalidateMailStatsQueries()
  } finally {
    await releaseSingleReadMutation()
    for (const item of targets) {
      if (!pendingReadRequests.has(item.key) && readOperationRevisions.get(item.key) === revisions.get(item.key)) { readOperationRevisions.delete(item.key) }
    }
  }
}
export async function markReadOptimistic(items: MailItem[]) {
  return setReadOptimistic(items, true)
}
const flagOperationRevisions = new Map<string, number>()
const pendingFlagRequests = new Map<string, Promise<void>>()
function scheduleFlagOperation(
  item: MailItem,
  nextFlagged: boolean,
  revision: number,
  priorFlagged: boolean | null,
  onLastSettled?: () => Promise<void>,
): Promise<void> {
  const key = mailKey(item)
  const previous = pendingFlagRequests.get(key)
  const run = (previous ? previous.catch(() => {}) : Promise.resolve()).then(async () => {
    try {
      const result = await mutationLimiter.run(() => postMailCoreMessageFlag(item.id, nextFlagged))
      if (result.success === false) throw new Error('服务器未接受旗标更新')
    } catch (err) {
      if (flagOperationRevisions.get(key) === revision) {
        patchCachedMail([key], { is_flagged: priorFlagged })
      }
      throw err
    }
  })
  pendingFlagRequests.set(key, run)
  return run.finally(() => {
    if (pendingFlagRequests.get(key) === run) {
      pendingFlagRequests.delete(key)
      if (flagOperationRevisions.get(key) === revision) flagOperationRevisions.delete(key)
      return onLastSettled?.()
    }
  })
}
export async function flagOptimisticMany(items: MailItem[], nextFlagged: boolean, deferRefresh = false): Promise<MailItem[]> {
  const unique = new Map<string, MailItem>()
  for (const item of items) {
    if (!item || typeof item.id !== 'string' || !item.id.trim()) continue
    const key = mailKey(item)
    if (!unique.has(key)) unique.set(key, item)
  }
  if (!unique.size) return []
  const chosen = [...unique.values()]
  const cachedIndex = buildCachedMailIndex()
  const revisions = new Map<string, number>()
  const priorFlagged = new Map<string, boolean | null>()
  for (const item of chosen) {
    const key = mailKey(item)
    revisions.set(key, (flagOperationRevisions.get(key) || 0) + 1)
    flagOperationRevisions.set(key, revisions.get(key)!)
    const cached = cachedIndex.get(key)
    priorFlagged.set(key, cached ? cached.is_flagged : item.is_flagged)
  }
  patchCachedMail(chosen.map((item) => mailKey(item)), { is_flagged: nextFlagged })
  // Register every per-message intent synchronously in original order; the shared limiter caps network concurrency.
  const runs = chosen.map((item) => {
    const key = mailKey(item)
    return scheduleFlagOperation(item, nextFlagged, revisions.get(key)!, priorFlagged.get(key) ?? null)
  })
  const results = await Promise.allSettled(runs)
  if (!deferRefresh) await invalidateMailListQueries().catch(() => {})
  return chosen.filter((_, index) => results[index].status === 'rejected')
}

export async function flagOptimistic(item: MailItem, nextFlagged: boolean, deferRefresh = false): Promise<void> {
  const key = mailKey(item)
  const revision = (flagOperationRevisions.get(key) || 0) + 1
  flagOperationRevisions.set(key, revision)
  const cached = findCachedMail(key)
  const priorFlagged = cached ? cached.is_flagged : item.is_flagged
  patchCachedMail([key], { is_flagged: nextFlagged })
  await scheduleFlagOperation(item, nextFlagged, revision, priorFlagged, deferRefresh ? undefined : async () => {
    await invalidateMailListQueries().catch(() => {})
  })
}
