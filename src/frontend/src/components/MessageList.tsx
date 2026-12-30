import { SwipeRow } from './swipe_row'
import { maskCodes } from '../lib/mask_codes'
import { CodeButtons, RecentCodes } from './verification_codes'
import { useSelection } from './use_selection'
import { Highlight, SearchTools } from './search_tools'
import { useLayoutEffect, memo, useCallback, useEffect, useMemo, useRef, useState, type Ref } from 'react'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Search, RefreshCw, CheckCircle, SortAsc, Paperclip, X, Check, Flag, Mail, MailOpen, Trash2, ExternalLink, PanelLeft } from 'lucide-react'
import { api, apiRequest } from '../api/client'
import { CollapseDisclosure, GlidingPill, RollingNumber } from '../design-system/motion'
import { PopoverSurface } from '../design-system/PopoverSurface'
import { usePopover } from '../design-system/usePopover'
import { syncPlanFailureDetail, syncPlanProgress, waitForSyncPlan, zeroTargetNote } from '../api/sync'
import { globalFolderStatsQueryOptions } from '../api/globalStats'
import { accountScope, applyCachedReadStateWithRollback, beginReadMutation, fetchAccounts, flagOptimistic, invalidateMailListQueries, invalidateMailStatsQueries, markReadOptimistic, setReadOptimistic, queryClient, queryKeys, removeCachedMail, type MailItem } from '../api/queries'
import { resolveViewScope, syncScopeForView } from '../lib/viewScope'
import { newSyncClientRequestId } from '../lib/syncClientId'
import { fetchGlobalStats, fetchMailCoreInbox, fetchMailCoreMessage, fetchMailCoreSearch, mailCoreToMailDetail, mailCoreToMailItem, postMailCoreMarkAllRead, postMailCoreMessageTrash } from '../api/mailCore'
import type { AccountFolderStatsItemOut, AccountFolderStatsOut } from '../api/schemaTypes'
import { hasMailId, mailKey } from '../lib/mailKey'
import { MOBILE_MAX_WIDTH, useIsWide } from '../lib/viewport'
import { listTitle } from '../lib/listTitle'
import { confirmAction, errorMessage } from '../lib/actions'
import { displayName } from '../lib/displayName'
import { formatListDate } from '../lib/listDate'
import { previewText } from '../lib/previewText'
import { useMailStore } from '../store/mailStore'
export const SEARCH_MIN_CHARS = 2
export const SEARCH_DEBOUNCE_MS = 250
const LIST_LIMIT = 100
const MESSAGE_ROW_HEIGHT = 96
const MESSAGE_ROW_GAP = 4
const MESSAGE_ROW_SLOT_HEIGHT = MESSAGE_ROW_HEIGHT + MESSAGE_ROW_GAP
const MESSAGE_LIST_OVERSCAN = 8
const FALLBACK_MESSAGE_LIST_HEIGHT = 600
function isCjkTrigger(q: string): boolean {
  const trimmed = q.trim()
  return trimmed.length >= 1 && /[\u4e00-\u9fa5]/.test(trimmed)
}
function isSearchTrigger(q: string): boolean {
  const trimmed = q.trim()
  if (isCjkTrigger(trimmed)) { return true }
  return trimmed.length >= SEARCH_MIN_CHARS
}
const MessageList = memo(function MessageList({ sidebarToggleRef }: { sidebarToggleRef?: Ref<HTMLButtonElement> }) {
  const view = useMailStore((s) => s.view)
  const selectedKey = useMailStore((s) => s.selectedKey)
  const setSelectedKey = useMailStore((s) => s.setSelectedKey)
  const setMobileView = useMailStore((s) => s.setMobileView)
  const hideCodes = useMailStore(s => s.hideCodes)
  const quickSender = useMailStore(s => s.quickSender)
  const search = useMailStore((s) => s.search)
  const setSearch = useMailStore((s) => s.setSearch)
  const listFilter = useMailStore((s) => s.listFilter)
  const setListFilter = useMailStore((s) => s.setListFilter)
  const sortNewest = useMailStore((s) => s.sortNewest)
  const toggleSort = useMailStore((s) => s.toggleSort)
  const sidebarCollapsed = useMailStore((s) => s.sidebarCollapsed)
  const mobileSidebarOpen = useMailStore((s) => s.mobileSidebarOpen)
  const toggleSidebar = useMailStore((s) => s.toggleSidebar)
  const toggleMobileSidebar = useMailStore((s) => s.toggleMobileSidebar)
  const wide = useIsWide()
  const [swipe, setSwipe] = useState('')
  const selectedIds = useMailStore((s) => s.selectedIds)
  const toggleSelected = useMailStore((s) => s.toggleSelected)
  const selectAll = useMailStore((s) => s.selectAll)
  const clearSelected = useMailStore((s) => s.clearSelected)
  const selectedIdSet = useMemo(() => new Set(selectedIds), [selectedIds])
  const [searchInput, setSearchInput] = useState(search)
  const previousSearch = useRef(search)
  const [isComposing, setIsComposing] = useState(false)
  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect -- sync local input when shared navigation search changes.
    setSearchInput(search)
  }, [search])
  useEffect(() => {
    if (previousSearch.current !== search) { previousSearch.current = search; return }
    if (searchInput === search) return
    if (isComposing) return
    const trimmed = searchInput.trim()
    if (!trimmed) {
      setSearch('')
      return
    }
    if (isCjkTrigger(trimmed)) {
      setSearch(searchInput)
      return
    }
    const timer = setTimeout(() => { setSearch(searchInput) }, SEARCH_DEBOUNCE_MS)
    return () => clearTimeout(timer)
  }, [searchInput, search, isComposing, setSearch])
  const accountsQuery = useQuery({ queryKey: queryKeys.accounts, queryFn: fetchAccounts })
  const accounts = accountsQuery.data || []
  const viewScope = resolveViewScope(view)
  const accountId = viewScope.accountId
  const groupId = viewScope.groupId
  const favoriteCategory = view.type === 'favorite' || view.type === 'group' ? view.category : undefined
  const folderId = viewScope.folderId
  const folderRole = viewScope.folderRole
  const effectiveFilter = favoriteCategory === 'unread' ? 'unread' : listFilter
  const term = search.trim()
  const searching = isSearchTrigger(term)
  const listScope = accountScope(accountId)
  interface InboxPageData {
    items: MailItem[]
    next_cursor: string | null
  }
  interface SearchPageData {
    items: MailItem[]
    next_cursor: string | null
    next_offset: number | null
    total: number
    unread_total: number | null
  }
  type SearchPageCursor = { cursor?: string; offset?: number }
  const is_unread = effectiveFilter === 'unread' ? false : undefined
  const is_flagged = listFilter === 'flagged' ? true : undefined
  const sortOrder = sortNewest ? 'desc' : 'asc'
  const inboxInfiniteQuery = useInfiniteQuery<InboxPageData, Error, { pages: InboxPageData[]; pageParams: (string | null)[] }, readonly unknown[], string | null>({
    queryKey: queryKeys.inbox(listScope, effectiveFilter, folderRole, sortOrder, folderId, groupId),
    queryFn: async ({ pageParam, signal }) => {
      const page = await fetchMailCoreInbox({
        limit: LIST_LIMIT,
        accountId,
        groupId,
        folder_id: folderId,
        is_read: is_unread,
        is_flagged: is_flagged,
        folder_role: folderId ? undefined : folderRole,
        sort_order: sortOrder,
        cursor: pageParam || undefined,
        signal,
      })
      return { items: page.items.filter(hasMailId).map(mailCoreToMailItem), next_cursor: page.next_cursor ?? null, }
    },
    initialPageParam: null,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? null,
    enabled: !searching,
    retry: false,
  })
  const searchInfiniteQuery = useInfiniteQuery<SearchPageData, Error, { pages: SearchPageData[]; pageParams: SearchPageCursor[] }, readonly unknown[], SearchPageCursor>({
    queryKey: [...queryKeys.search(term, listScope, groupId, folderId, folderRole, effectiveFilter), ...(quickSender ? ['exact-sender'] : [])],
    queryFn: async ({ pageParam, signal }) => {
      const page = await fetchMailCoreSearch(term, {
        exactSender: !!quickSender,
        accountId,
        groupId,
        folderId,
        folderRole: folderId ? undefined : (folderRole !== 'inbox' ? folderRole : undefined),
        is_read: is_unread,
        is_flagged: is_flagged,
        cursor: pageParam.cursor,
        limit: LIST_LIMIT,
        offset: pageParam.offset ?? 0,
        signal,
      })
      return {
        items: page.items.filter(hasMailId).map(m => ({ ...mailCoreToMailItem(m), matchContext: page.contexts?.[m.id] })),
        next_cursor: page.next_cursor ?? null,
        next_offset: page.next_offset ?? null,
        total: page.total,
        unread_total: typeof page.unread_total === 'number' ? page.unread_total : null,
      }
    },
    initialPageParam: { offset: 0 },
    getNextPageParam: (lastPage) => {
      if (lastPage.next_cursor) return { cursor: lastPage.next_cursor, offset: lastPage.next_offset ?? 0 }
      if (lastPage.next_offset !== null && lastPage.next_offset !== undefined) return { offset: lastPage.next_offset }
      return null
    },
    enabled: searching,
    retry: false,
  })
  const folderStatsScope = groupId ? `group:${groupId}` : accountId ? `account:${accountId}` : 'all'
  const enabledStatsAccountIds = accounts
    .filter((account) => account.sync_enabled !== false)
    .map((account) => account.id)
  const shareGlobalStats = !groupId && !accountId && enabledStatsAccountIds.length > 0
  const globalStatsOptions = globalFolderStatsQueryOptions(enabledStatsAccountIds, folderRole)
  const sharedStatsQuery = useQuery({
    ...globalStatsOptions,
    enabled: shareGlobalStats && !searching,
  })
  const folderStatsQuery = useQuery({
    queryKey: ['mail-core', 'folder-stats', folderStatsScope, folderRole, folderId ?? ''],
    queryFn: async ({ signal }) => {
      if (groupId) {
        const stats = await fetchGlobalStats(signal, groupId, folderRole)
        return { total: stats.total_count ?? null, unread: stats.total_unread }
      }
      if (accountId) {
        const stats = await apiRequest<AccountFolderStatsOut>(`/api/mail/accounts/${encodeURIComponent(accountId)}/folder-stats`, { signal }).catch(() => null)
        if (!stats) return null
        if (stats.folders.length === 0) { return { total: null, unread: null } }
        const targetFolders = folderId
          ? stats.folders.filter((f: AccountFolderStatsItemOut) => String(f.folder_id) === folderId)
          : stats.folders.filter((f: AccountFolderStatsItemOut) => f.role === folderRole && f.selectable !== false)
        const sumKnown = (values: Array<number | null>): number | null =>
          values.some((value) => value === null)
            ? null
            : values.reduce<number>((sum, value) => sum + (value ?? 0), 0)
        return {
          total: targetFolders.length ? sumKnown(targetFolders.map((folder) => folder.total_count)) : 0,
          unread: targetFolders.length ? sumKnown(targetFolders.map((folder) => folder.unread_count)) : 0,
        }
      }
      return { total: 0, unread: 0 }
    },
    enabled: !shareGlobalStats && (Boolean(groupId) || Boolean(accountId) || accounts.length > 0) && !searching,
    retry: false,
  })
  const folderStats = shareGlobalStats
    ? sharedStatsQuery.data
      ? { total: sharedStatsQuery.data.total_count ?? null, unread: sharedStatsQuery.data.total_unread }
      : undefined
    : folderStatsQuery.data
  const folderStatsFailed = shareGlobalStats ? sharedStatsQuery.isError : folderStatsQuery.isError
  const active = searching ? searchInfiniteQuery : inboxInfiniteQuery
  const pages = active.data?.pages
  const raw: MailItem[] = useMemo(() => {
    const all = (pages ?? []).flatMap((p) => p.items)
    const seen = new Set<string>()
    const deduped: MailItem[] = []
    for (const item of all) {
      if (!seen.has(item.id)) {
        seen.add(item.id)
        deduped.push(item)
      }
    }
    return deduped
  }, [pages])
  const hasMore = Boolean(searching ? searchInfiniteQuery.hasNextPage : inboxInfiniteQuery.hasNextPage)
  const loadingMore = Boolean(searching ? searchInfiniteQuery.isFetchingNextPage : inboxInfiniteQuery.isFetchingNextPage)
  const firstSearchPage = searchInfiniteQuery.data?.pages?.[0]
  const totalCount = searching ? (firstSearchPage?.total ?? null) : (folderStats?.total ?? null)
  const serverUnread = searching ? (firstSearchPage?.unread_total ?? null) : (folderStats?.unread ?? null)
  const totalUnknown = !searching && (folderStatsFailed || folderStats === undefined || folderStats === null || folderStats.total === null)
  const unreadUnknown = searching ? raw.some((m) => m.is_read === null) : (
    folderStatsFailed ||
    folderStats === undefined ||
    folderStats === null ||
    folderStats.unread === null
  )
  const unreadCount = unreadUnknown ? null : searching ? (serverUnread ?? raw.filter((m) => m.is_read === false).length) : serverUnread ?? 0
  const [actionStatus, setActionStatus] = useState('')
  const sentinelRef = useRef<HTMLDivElement | null>(null)
  const waitingForPage = active.isLoading
  const pendingScrollTopRef = useRef(0)
  const restoreScroll = useRef<number | null>(null)
  const messageListRef = useRef<HTMLDivElement | null>(null)
  const [messageListScrollTop, setMessageListScrollTop] = useState(0)
  useLayoutEffect(() => {
    if (restoreScroll.current !== null && waitingForPage) return
    const top = restoreScroll.current ?? 0
    restoreScroll.current = null
    if (messageListRef.current) messageListRef.current.scrollTop = top
    pendingScrollTopRef.current = top
    // oxlint-disable-next-line react/set-state-in-effect -- align the virtual window before paint
    setMessageListScrollTop(top)
  }, [term, quickSender, waitingForPage])
  const [messageListHeight, setMessageListHeight] = useState(FALLBACK_MESSAGE_LIST_HEIGHT)
  useEffect(() => {
    const element = messageListRef.current
    if (!element) return
    const updateHeight = () => { setMessageListHeight(element.clientHeight || FALLBACK_MESSAGE_LIST_HEIGHT) }
    updateHeight()
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', updateHeight)
      return () => window.removeEventListener('resize', updateHeight)
    }
    const observer = new ResizeObserver(updateHeight)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const fetchMore = active.fetchNextPage
  const handleLoadMore = useCallback(async () => {
    if (loadingMore || !hasMore) return
    try {
      await fetchMore()
    } catch (err) {
      setActionStatus(errorMessage(err, '加载更多失败'))
    }
  }, [loadingMore, hasMore, fetchMore, setActionStatus])
  useEffect(() => {
    const sentinel = sentinelRef.current
    if (!sentinel || !hasMore || loadingMore) return
    if (typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver((entries) => { if (entries.some((e) => e.isIntersecting)) { void handleLoadMore() } }, { rootMargin: '200px' })
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [hasMore, loadingMore, handleLoadMore])
  const scrollRafRef = useRef<number | null>(null)
  useEffect(() => () => {
    if (scrollRafRef.current !== null) cancelAnimationFrame(scrollRafRef.current)
    scrollRafRef.current = null
  }, [])
  const handleScroll = useCallback(
    (e: React.UIEvent<HTMLDivElement>) => {
      setSwipe('')
      const { scrollTop, scrollHeight, clientHeight } = e.currentTarget
      if (scrollHeight - scrollTop - clientHeight <150) { void handleLoadMore() }
      pendingScrollTopRef.current = scrollTop
      if (scrollRafRef.current === null) {
        scrollRafRef.current = requestAnimationFrame(() => {
          scrollRafRef.current = null
          const next = pendingScrollTopRef.current
          setMessageListScrollTop((previous) => (previous === next ? previous : next))
        })
      }
    },
    [handleLoadMore],
  )
  const visible = useMemo(() => {
    return raw.filter((m) => {
      if ((favoriteCategory === 'unread' || listFilter === 'unread') && m.is_read !== false) return false
      if (listFilter === 'flagged' && !m.is_flagged) return false
      return true
    })
  }, [raw, favoriteCategory, listFilter])
  const virtualWindow = useMemo(() => {
    const firstVisible = Math.min(visible.length, Math.floor(messageListScrollTop / MESSAGE_ROW_SLOT_HEIGHT))
    const start = Math.max(0, firstVisible - MESSAGE_LIST_OVERSCAN)
    const visibleCount = Math.max(1, Math.ceil(messageListHeight / MESSAGE_ROW_SLOT_HEIGHT))
    const end = Math.min(visible.length, firstVisible + visibleCount + MESSAGE_LIST_OVERSCAN,)
    return { start, end, items: visible.slice(start, end) }
  }, [visible, messageListHeight, messageListScrollTop])
  const loading = active.isLoading && !active.data
  const failure = active.error ? errorMessage(active.error, '加载邮件失败') : ''
  const isUnreadView = favoriteCategory === 'unread' || listFilter === 'unread'
  const displayTotal = isUnreadView ? unreadCount : (totalCount !== null ? Math.max(totalCount, visible.length) : visible.length)
  const countLabel = loading ? '正在拉取邮件…' : `${(isUnreadView ? unreadUnknown : totalUnknown) ? '—' : displayTotal ?? '—'} 封邮件 · ${unreadUnknown ? '—' : unreadCount} 封未读`
  const selecting = selectedIds.length > 0
  const title = listTitle(view, listFilter)
  const [contextMenu, setContextMenu] = useState<{
    x: number
    y: number
    mail: MailItem
  } | null>(null)
  const listPaneRef = useRef<HTMLElement | null>(null)
  const contextVirtualAnchor = contextMenu
    ? { top: contextMenu.y, left: contextMenu.x, width: 0, bottom: contextMenu.y }
    : null
  const contextPopover = usePopover<HTMLElement>({
    open: Boolean(contextMenu),
    onOpenChange: (next) => {
      if (!next) setContextMenu(null)
    },
    virtualAnchor: contextVirtualAnchor,
    resolvePortalTarget: () => listPaneRef.current,
    initialFocus: 'first-menuitem',
  })
  async function handleToggleRead(m: MailItem) {
    contextPopover.hide(true)
    try {
      await setReadOptimistic([m], m.is_read !== true)
    } catch (err) {
      setActionStatus('标记失败：' + errorMessage(err))
    }
  }
  async function handleToggleFlag(m: MailItem) {
    contextPopover.hide(true)
    try {
      await flagOptimistic(m, !m.is_flagged)
    } catch (err) {
      setActionStatus('标记失败：' + errorMessage(err))
    }
  }
  async function handleTrash(m: MailItem) {
    contextPopover.hide(true)
    if (!confirmAction(`将「${maskCodes(m.subject, m.codes, hideCodes)}」移到废纸篓？`)) return
    try {
      const result = await postMailCoreMessageTrash(m.id)
      if (result.success === false) throw new Error('删除失败')
      removeCachedMail([mailKey(m)])
      if (useMailStore.getState().selectedKey === mailKey(m)) setSelectedKey(null)
      await Promise.all([invalidateMailListQueries(), invalidateMailStatsQueries()])
    } catch (err) {
      setActionStatus('删除失败：' + errorMessage(err))
    }
  }
  async function markAll() {
    const unreadKeys = raw.filter((m) => m.is_read === false).map(mailKey)
    const finishReadMutation = await beginReadMutation()
    const rollbackOptimisticRead = unreadKeys.length ? applyCachedReadStateWithRollback(unreadKeys, true, false) : null
    try {
      await postMailCoreMarkAllRead({ accountId, groupId, folder_role: folderId ? undefined : folderRole, folder_id: folderId, is_flagged: is_flagged, ...(searching ? { q: term } : {}), })
      rollbackOptimisticRead?.commit()
      await Promise.all([invalidateMailListQueries(), invalidateMailStatsQueries()])
      setActionStatus('')
    } catch (err) {
      rollbackOptimisticRead?.()
      await Promise.all([invalidateMailListQueries(), invalidateMailStatsQueries()])
      setActionStatus(`标记全部已读失败：${errorMessage(err)}`)
    } finally {
      await finishReadMutation()
    }
  }
  function prefetchMessageDetail(messageId: string) {
    if (import.meta.env.MODE === 'test' || !messageId) return
    void queryClient.prefetchQuery({ queryKey: ['detail', 'mail-core', messageId], queryFn: async ({ signal }) => mailCoreToMailDetail(await fetchMailCoreMessage(messageId, signal)), })
  }
  function openMessage(m: MailItem) {
    setSelectedKey(mailKey(m))
    if (window.innerWidth <= MOBILE_MAX_WIDTH) setMobileView('detail')
    if (m.is_read === false) { markReadOptimistic([m]).catch((err) => setActionStatus(`标记已读失败：${errorMessage(err)}`)) }
  }
  interface SyncGeneration {
    id: number
    active: boolean
  }
  interface SyncViewState {
    generationId: number
    isSyncing: boolean
    progress: { text: string; isError: boolean } | null
    failure: string | null
  }
  const [syncView, setSyncView] = useState<SyncViewState>({ generationId: 0, isSyncing: false, progress: null, failure: null })
  const [currentGeneration, setCurrentGeneration] = useState(0)
  const generationRef = useRef<SyncGeneration>({ id: 0, active: true })
  const bumpGeneration = useCallback((): SyncGeneration => {
    const previous = generationRef.current
    previous.active = false
    const next: SyncGeneration = { id: previous.id + 1, active: true }
    generationRef.current = next
    setCurrentGeneration(next.id)
    return next
  }, [])
  const updateSyncView = (generation: SyncGeneration, update: (prev: SyncViewState) => SyncViewState) => { setSyncView((prev) => (generation.active ? update(prev) : prev)) }
  const equalProgress = (a: SyncViewState['progress'], b: SyncViewState['progress']) => a === b || (!!a && !!b && a.text === b.text && a.isError === b.isError)
  const setProgressFor = (generation: SyncGeneration, next: SyncViewState['progress']) => { updateSyncView(generation, (prev) => (equalProgress(prev.progress, next) ? prev : { ...prev, progress: next })) }
  const syncViewIsCurrent = syncView.generationId === currentGeneration
  const isSyncing = syncViewIsCurrent && syncView.isSyncing
  const syncProgress = syncViewIsCurrent ? syncView.progress : null
  const syncFailure = syncViewIsCurrent ? syncView.failure : null
  useEffect(() => useMailStore.subscribe((state, prev) => { if (state.view !== prev.view) bumpGeneration() }), [bumpGeneration])
  useEffect(() => () => { generationRef.current.active = false }, [])
  async function syncCurrentScope() {
    if (isSyncing) return
    const generation = bumpGeneration()
    setSyncView({ generationId: generation.id, isSyncing: true, progress: null, failure: null })
    try {
      const plan = await api.createSyncIntent({ client_request_id: newSyncClientRequestId(), trigger: 'manual', scope: syncScopeForView(viewScope), })
      const note = zeroTargetNote(plan.zero_target_reason)
      if (note && plan.state !== 'failed') {
        setProgressFor(generation, { text: note, isError: false })
        return
      }
      const { plan: finalPlan, cancelled } = await waitForSyncPlan(plan, {
        isCancelled: () => !generation.active,
        onProgress: (current) => {
          const progress = syncPlanProgress(current)
          setProgressFor(generation, progress.total > 0 ? { text: `正在同步 ${progress.satisfied}/${progress.total}`, isError: false } : null,)
        },
      })
      if (cancelled || !generation.active) return
      const failure = syncPlanFailureDetail(finalPlan)
      if (failure) updateSyncView(generation, (prev) => ({ ...prev, failure: `立即同步失败：${failure}` }))
      setProgressFor(generation, null)
      await Promise.all([ invalidateMailListQueries(), invalidateMailStatsQueries(), queryClient.invalidateQueries({ queryKey: queryKeys.accounts }), queryClient.invalidateQueries({ queryKey: queryKeys.stats }), ])
    } catch (err) {
      if (generation.active) { updateSyncView(generation, (prev) => ({ ...prev, failure: `立即同步失败：${errorMessage(err)}` })) }
    } finally {
      updateSyncView(generation, (prev) => ({ ...prev, isSyncing: false }))
    }
  }
  const { updating, failures, applySelection, clearFailures, retryFailure } = useSelection(
    visible, selectedIds, JSON.stringify([view, listFilter, term, !!quickSender]),
  )
  return (
    <section ref={listPaneRef} className="list-pane" aria-label="邮件列表">
      <div className="list-header">
        <div className="list-title-row">
          <div className="list-heading" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <button
              ref={sidebarToggleRef}
              data-ui="ML01"
              data-testid="sidebar-toggle"
              type="button"
              className="list-primary-btn sidebar-expand-btn"
              title={wide ? (sidebarCollapsed ? '展开侧栏' : '收起侧栏') : (mobileSidebarOpen ? '关闭导航' : '打开导航')}
              aria-label={wide ? (sidebarCollapsed ? '展开侧栏' : '收起侧栏') : (mobileSidebarOpen ? '关闭导航' : '打开导航')}
              aria-expanded={wide ? !sidebarCollapsed : mobileSidebarOpen}
              onClick={wide ? toggleSidebar : toggleMobileSidebar}
            >
              <PanelLeft size={16} />
            </button>
            <div>
              <div data-ui="ML02" className="list-title" title={title}>{title}</div>
              <div className="list-count ds-tabular-num" aria-live="polite">
                {loading ? (
                  countLabel
                ) : (
                  <>
                    <RollingNumber value={(isUnreadView ? unreadUnknown : totalUnknown) ? null : displayTotal} /> 封邮件 ·{' '}
                    <RollingNumber value={unreadUnknown ? null : unreadCount} /> 封未读
                  </>
                )}
              </div>
            </div>
          </div>
          <div className="list-primary-actions">
            <button data-ui="ML03" className={`list-primary-btn ${isSyncing ? 'loading' : ''}`} title="立即同步" aria-label="立即同步" disabled={isSyncing} onClick={syncCurrentScope} >
              <RefreshCw size={16} className={isSyncing ? 'spin' : ''} />
            </button>
          </div>
        </div>
        <label className="list-search">
          <Search size={16} />
          <input
            data-ui="ML04"
            name="search"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            onCompositionStart={() => setIsComposing(true)}
            onCompositionEnd={(e) => {
              setIsComposing(false)
              setSearchInput(e.currentTarget.value)
            }}
            placeholder="搜索邮件（主题 / 发件人 / 收件人 / 正文）"
            aria-label="搜索邮件"
          />
          {searchInput && (
            <button
              data-ui="ML05"
              className="list-primary-btn"
              title="清除搜索"
              aria-label="清除搜索"
              onClick={() => {
                setSearchInput('')
                setSearch('')
              }}
            >
              <X size={14} />
            </button>
          )}
        </label>
        {quickSender && <button className="sort-btn" onClick={() => {
          restoreScroll.current = quickSender.scroll
          setSearchInput(quickSender.query)
          setSearch(quickSender.query)
          useMailStore.setState({ listFilter: quickSender.filter, sortNewest: quickSender.newest })
        }}>返回之前的列表</button>}
        <RecentCodes />
        <SearchTools term={searching ? term : ''} />
        {selecting ? (
          <div style={{ height: 'auto', flexWrap: 'wrap' }} className="list-controls selection-bar" role="toolbar" aria-label="多选操作">
            <span className="selection-count ds-tabular-num">已选 <RollingNumber value={selectedIds.length} /> 封</span>
            <div className="list-control-group" style={{ flexWrap: 'wrap', maxWidth: '100%' }}>
              {(['设为已读','设为未读','标星','取消标星'] as const).map(action =>
                <button className="sort-btn" key={action} aria-label={action} disabled={updating} onClick={() => void applySelection(action)}>{action}</button>)}
              <button data-ui="ML19" disabled={updating} className="sort-btn" onClick={() => { setSwipe(''); selectAll(visible.map((m) => mailKey(m))) }} title="选择当前列表全部邮件">全选</button>
              <button data-ui="ML17" className="sort-btn danger" disabled={updating} onClick={() => void applySelection('删除')} title="移到废纸篓（删除所选）" aria-label="移到废纸篓（删除所选）">移到废纸篓</button>
              <button data-ui="ML18" className="sort-btn" onClick={() => { clearSelected(); clearFailures(); setActionStatus('') }} title="取消选择">取消</button>
            </div>
          </div>
        ) : (
          <div className="list-controls">
            <div className="segmented" role="tablist" aria-label="筛选">
              <button data-ui="ML20" role="tab" aria-selected={listFilter === 'all'} className={`segment-btn ${listFilter === 'all' ? 'active' : ''}`} onClick={() => setListFilter('all')} >
                {listFilter === 'all' && <GlidingPill layoutId="mail-list-filter-pill" />}
                <span className="segment-btn-label">全部</span>
              </button>
              <button data-ui="ML21" role="tab" aria-selected={listFilter === 'unread'} className={`segment-btn ${listFilter === 'unread' ? 'active' : ''}`} onClick={() => setListFilter('unread')} >
                {listFilter === 'unread' && <GlidingPill layoutId="mail-list-filter-pill" />}
                <span className="segment-btn-label">未读</span>
              </button>
              <button data-ui="ML22" role="tab" aria-selected={listFilter === 'flagged'} className={`segment-btn ${listFilter === 'flagged' ? 'active' : ''}`} onClick={() => setListFilter('flagged')} >
                {listFilter === 'flagged' && <GlidingPill layoutId="mail-list-filter-pill" />}
                <span className="segment-btn-label">已标记</span>
              </button>
            </div>
            <div className="list-control-group">
              <button data-ui="ML07" className="mark-all-btn" onClick={markAll} disabled={!!quickSender || unreadCount === 0} title="将当前列表中的邮件全部标为已读" aria-label="全部标为已读">
                <CheckCircle size={13} />
                <span className="mark-label">全部已读</span>
              </button>
              <button className="sort-btn" onClick={() => { setSwipe(''); selectAll(visible.map((m) => mailKey(m))) }} title="选择当前列表全部邮件" disabled={!visible.length}>
                全选
              </button>
              <button data-ui="ML06" className="sort-btn" onClick={toggleSort} title="切换邮件排序" aria-label={sortNewest ? '排序：最新优先' : '排序：最早优先'}>
                <SortAsc size={14} />
                <span>{sortNewest ? '最新' : '最早'}</span>
              </button>
            </div>
          </div>
        )}
      </div>
      {failures.length > 0 && <div role="alert" style={{ maxHeight: 120, overflow: 'auto' }}>
        操作失败，点击单项重试：{failures.map(m => <button key={m.id} disabled={updating} className="sort-btn" onClick={() => void retryFailure(m)}>{m.accountEmail} · {maskCodes(m.subject, m.codes, true) || m.id}</button>)}
      </div>}
      <CollapseDisclosure open={Boolean(actionStatus && actionStatus.includes('失败'))}>
        <div role="status" className="list-note error">{actionStatus}</div>
      </CollapseDisclosure>
      <CollapseDisclosure open={Boolean(syncFailure)}>
        <div role="status" className="list-note error">{syncFailure}</div>
      </CollapseDisclosure>
      <CollapseDisclosure open={Boolean(syncProgress)}>
        {syncProgress && (
          <div role="status" className={`list-note ${syncProgress.isError ? 'error' : ''}`} data-testid="sync-progress" >
            {syncProgress.text}
          </div>
        )}
      </CollapseDisclosure>
      <CollapseDisclosure open={Boolean(failure)}>
        <div role="alert" className="list-note error">{failure}</div>
      </CollapseDisclosure>
      <div ref={messageListRef} className={`message-list windowed ${selecting ? 'selecting' : ''}`} onScroll={handleScroll}>
        {!loading && visible.length === 0 && (
          <div data-ui="ML13" style={{ padding: 45, textAlign: 'center', color: 'var(--muted)', fontSize: 12 }}>
            {accounts.length === 0 ? '暂无账户' : searching ? '没有匹配的邮件' : '没有邮件'}
          </div>
        )}
        {visible.length > 0 && virtualWindow.start > 0 && (
          <div aria-hidden="true" className="message-list-spacer" style={{ height: virtualWindow.start * MESSAGE_ROW_SLOT_HEIGHT }} />
        )}
        {virtualWindow.items.map((m) => {
          const key = mailKey(m)
          const checked = selectedIdSet.has(key)
          const subject = maskCodes(m.subject, m.codes, hideCodes)
          const preview = maskCodes(m.matchContext || previewText(m.body_preview), m.codes, hideCodes)
          return (
            <SwipeRow key={key} id={key} height={MESSAGE_ROW_SLOT_HEIGHT} disabled={wide || selecting} active={swipe} setActive={setSwipe}
              read={m.is_read} toggle={() => void handleToggleRead(m)} remove={() => void handleTrash(m)}>
              <article
                data-ui="ML08"
                tabIndex={0}
                aria-label={`邮件：${subject || '（无主题）'}，来自 ${displayName(m.from)}`}
                className={`message-row apple-card ${selectedKey === key ? 'selected' : ''} ${m.is_read === false ? 'unread' : ''} ${checked ? 'checked' : ''}`}
                style={{ height: MESSAGE_ROW_HEIGHT, width: !wide && !selecting && swipe.slice(1) === key ? 'calc(100% - 78px)' : '100%', flex: "none" }}
                onPointerEnter={() => prefetchMessageDetail(m.id)}
                onClick={() => openMessage(m)}
                onContextMenu={(e) => {
                  e.preventDefault()
                  contextPopover.anchorRef.current = e.currentTarget
                  setContextMenu({ x: e.clientX, y: e.clientY, mail: m })
                  setSelectedKey(mailKey(m))
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    openMessage(m)
                  }
                }}
              >
                <button className="message-check" role="checkbox" aria-checked={checked} aria-label={`选择邮件：${subject}`} onClick={(e) => { e.stopPropagation(); setSwipe(''); toggleSelected(key) }} onKeyDown={(e) => e.stopPropagation()} title="选择邮件" >
                  {checked && <Check size={12} />}
                </button>
                <div className="message-content">
                  <div className="message-top">
                    <span data-ui="ML09" className="sender">
                      {m.is_read === false && <span className="unread-dot" aria-label="未读" />}
                      {displayName(m.from)}
                    </span>
                    <div className="message-meta">
                      {!selecting && <CodeButtons codes={m.codes} />}
                      {m.is_flagged && <Flag size={12} aria-label="已标记" />}
                      {m.has_attachments && <Paperclip size={12} aria-label="有附件" />}
                      <time data-ui="ML11" className="message-date">{formatListDate(m.date)}</time>
                    </div>
                  </div>
                  <div data-ui="ML10" className="subject"><Highlight text={subject} term={searching ? term : ''} /></div>
                  <div data-ui="ML12" className="preview"><Highlight context={!!m.matchContext} text={preview} term={searching ? term : ''} /></div>
                </div>
              </article>
            </SwipeRow>
          )
        })}
        {visible.length > 0 && virtualWindow.end < visible.length && (
          <div aria-hidden="true" className="message-list-spacer" style={{ height: (visible.length - virtualWindow.end) * MESSAGE_ROW_SLOT_HEIGHT }} />
        )}
        {!loading && (
          <div className="list-footer" style={{ padding: '16px', textAlign: 'center' }}>
            {hasMore && (
              <div ref={sentinelRef} className="list-sentinel" style={{ height: 1, width: '100%', pointerEvents: 'none' }} />
            )}
            {loadingMore ? (
              <div className="list-loading-more" style={{ fontSize: 12, color: 'var(--muted)', display: 'inline-flex', alignItems: 'center', gap: 6, justifyContent: 'center', }} >
                <RefreshCw size={13} className="spin" />
                <span>正在加载更多邮件…</span>
              </div>
            ) : !hasMore && visible.length > 0 ? (
              <span className="list-all-loaded" style={{ fontSize: 11, color: 'var(--muted)' }}>
                已加载全部邮件
              </span>
            ) : null}
          </div>
        )}
      </div>
      <PopoverSurface controller={contextPopover} className="context-menu" role="menu" onClick={(e) => e.stopPropagation()}>
        {contextMenu && (
          <>
            <button
              type="button"
              className="context-menu-item"
              role="menuitem"
              onClick={() => {
                const m = contextMenu.mail
                contextPopover.hide(true)
                openMessage(m)
              }}
            >
              <ExternalLink size={14} />
              <span>打开</span>
            </button>
            <div className="context-menu-separator" />
            <button type="button" className="context-menu-item" role="menuitem" onClick={() => handleToggleRead(contextMenu.mail)} >
              {contextMenu.mail.is_read ? <Mail size={14} /> : <MailOpen size={14} />}
              <span>{contextMenu.mail.is_read ? '标为未读' : '标为已读'}</span>
            </button>
            <button type="button" className="context-menu-item" role="menuitem" onClick={() => handleToggleFlag(contextMenu.mail)} >
              <Flag size={14} />
              <span>{contextMenu.mail.is_flagged ? '取消旗标' : '标记旗标'}</span>
            </button>
            <div className="context-menu-separator" />
            <button type="button" className="context-menu-item danger" role="menuitem" onClick={() => handleTrash(contextMenu.mail)} >
              <Trash2 size={14} />
              <span>移到废纸篓</span>
            </button>
          </>
        )}
      </PopoverSurface>
    </section>
  )
})
export default MessageList
