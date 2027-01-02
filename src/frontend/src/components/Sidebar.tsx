import SenderPicker from './sender_picker'
import { memo, useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  AlertCircle,
  ArrowDownWideNarrow,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Folder as FolderIcon,
  FolderPlus,
  Inbox,
  MailOpen,
  Plus,
  Search,
  Settings,
  ShieldCheck,
  Upload,
  X,
} from 'lucide-react'
import { motion } from 'motion/react'
import { api } from '../api/client'
import { fetchAccounts, fetchGroups, queryClient, queryKeys, resetGroupMailQueries } from '../api/queries'
import { globalFolderStatsQueryOptions, selectSidebarStats } from '../api/globalStats'
import { AnimatedChevron, RollingNumber } from '../design-system/motion'
import { useDismissLayer } from '../design-system/useDismissLayer'
import { EASE_OUT_QUINT, IS_TEST_ENV } from '../design-system/motionTokens'
import { confirmAction, errorMessage } from '../lib/actions'
import { buildSidebarMemberships, compareAccounts, isSidebarLayoutReady, orderedMembers } from '../lib/sidebar_layout'
import { clearLocalAccountFilter, useMailStore, type FavoriteCategory } from '../store/mailStore'
import { useIsWide } from '../lib/viewport'
import AccountIcon from './AccountIcon'
import CopyAddress from './CopyAddress'
import { AccountFolders } from './sidebar/AccountFolders'
import { SidebarGroupSection } from './sidebar/SidebarGroupSection'
import {
  CATEGORY_ITEMS,
  matchesAccountSearch,
  moveBefore,
  sameMembership,
  useScopedSearchDismiss,
  type DragPayload,
  type SidebarLayout,
} from './sidebar/sidebarUtils'

function renderDisclosureIcon(expanded: boolean) {
  if (IS_TEST_ENV) {
    return expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />
  }
  return (
    <AnimatedChevron expanded={expanded}>
      <ChevronRight size={14} />
    </AnimatedChevron>
  )
}

function Sidebar() {
  const codesOpen = useMailStore(s => s.codesOpen)
  const codesAccountId = useMailStore(s => s.codesAccountId)
  const outboxOpen = useMailStore(s => s.outboxOpen)
  const outboxAccountId = useMailStore(s => s.outboxAccountId)
  const openCodes = useMailStore(s => s.openCodes)
  const openCodesAccount = useMailStore(s => s.openCodesAccount)
  const openOutbox = useMailStore(s => s.openOutbox)
  const openOutboxAccount = useMailStore(s => s.openOutboxAccount)
  const view = useMailStore((state) => state.view)
  const setView = useMailStore((state) => state.setView)
  const setSearch = useMailStore((state) => state.setSearch)
  const listFilter = useMailStore((state) => state.listFilter)
  const setListFilter = useMailStore((state) => state.setListFilter)
  const openSettings = useMailStore((state) => state.openSettings)
  const sidebarSections = useMailStore((state) => state.sidebarSections)
  const toggleSidebarSection = useMailStore((state) => state.toggleSidebarSection)
  const expandedGroups = useMailStore((state) => state.expandedSidebarGroups)
  const toggleExpandedGroup = useMailStore((state) => state.toggleSidebarGroup)
  const expandedAccounts = useMailStore((state) => state.expandedSidebarAccounts)
  const toggleExpandedAccount = useMailStore((state) => state.toggleSidebarAccount)
  const expandedCategories = useMailStore((state) => state.expandedSidebarCategories)
  const toggleExpandedCategory = useMailStore((state) => state.toggleSidebarCategory)
  const mobileSidebarOpen = useMailStore((state) => state.mobileSidebarOpen)
  const closeMobileSidebar = useMailStore((state) => state.closeMobileSidebar)
  const clearSelected = useMailStore((state) => state.clearSelected)
  const wide = useIsWide()
  const drawerOpen = mobileSidebarOpen && !wide
  const sidebarRef = useRef<HTMLElement | null>(null)

  const [openGroupSearchIds, setOpenGroupSearchIds] = useState<string[]>([])
  const [groupSearchTerms, setGroupSearchTerms] = useState<Record<string, string>>({})
  const [masterSearchOpen, setMasterSearchOpen] = useState(false)
  const [masterSearchTerm, setMasterSearchTerm] = useState('')

  const groupsQuery = useQuery({ queryKey: queryKeys.groups, queryFn: fetchGroups })
  const accountsQuery = useQuery({ queryKey: queryKeys.accounts, queryFn: fetchAccounts })
  const layoutQuery = useQuery({ queryKey: queryKeys.sidebarLayout, queryFn: () => api.getSidebarLayout() })

  const groups = useMemo(() => groupsQuery.data || [], [groupsQuery.data])
  const accounts = useMemo(() => accountsQuery.data || [], [accountsQuery.data])
  const enabledAccounts = useMemo(
    () => (accountsQuery.data || []).filter((account) => account.sync_enabled !== false),
    [accountsQuery.data],
  )
  const enabledAccountIds = useMemo(() => new Set(enabledAccounts.map((account) => account.id)), [enabledAccounts])

  const masterSearchActive = masterSearchTerm.trim().length > 0
  const masterSectionExpanded = sidebarSections.accountList || masterSearchOpen
  const filteredMasterAccounts = useMemo(
    () =>
      masterSearchActive
        ? enabledAccounts.filter((account) => matchesAccountSearch(account, masterSearchTerm))
        : enabledAccounts,
    [enabledAccounts, masterSearchActive, masterSearchTerm],
  )

  const localFilterAccountId = outboxOpen ? outboxAccountId : codesOpen ? codesAccountId : undefined
  const selectedAccountId = localFilterAccountId ??
    (view.type === 'account' || view.type === 'folder' || view.type === 'favorite' ? view.accountId : undefined)

  useEffect(() => {
    if (!accountsQuery.isSuccess || !selectedAccountId || enabledAccountIds.has(selectedAccountId)) return
    if (localFilterAccountId) clearLocalAccountFilter(localFilterAccountId)
    else setView({ type: 'allInbox' })
    setSearch('')
    clearSelected()
  }, [accountsQuery.isSuccess, clearSelected, enabledAccountIds, localFilterAccountId, selectedAccountId, setSearch, setView])

  const visibleAccounts = enabledAccounts
  const [actionError, setActionError] = useState('')
  const [newGroupOpen, setNewGroupOpen] = useState(false)
  const [newGroupName, setNewGroupName] = useState('')
  const [editingGroupId, setEditingGroupId] = useState<string | null>(null)
  const [editingGroupName, setEditingGroupName] = useState('')
  const [openMenuGroupId, setOpenMenuGroupId] = useState<string | null>(null)
  const [savingLayout, setSavingLayout] = useState(false)
  const [savingRename, setSavingRename] = useState(false)

  const dragPayload = useRef<DragPayload | null>(null)
  const layoutSaveInFlight = useRef(false)
  const renameSaveInFlight = useRef(false)
  const groupMenuTrigger = useRef<HTMLButtonElement | null>(null)
  const newGroupTrigger = useRef<HTMLButtonElement | null>(null)
  const newGroupFormRef = useRef<HTMLFormElement | null>(null)
  const masterSearchInputRef = useRef<HTMLInputElement | null>(null)
  const masterSearchTriggerRef = useRef<HTMLButtonElement | null>(null)
  const masterSearchContainerRef = useRef<HTMLDivElement | null>(null)

  useScopedSearchDismiss({
    open: masterSearchOpen,
    containerRef: masterSearchContainerRef,
    triggerRef: masterSearchTriggerRef,
    onClose: (restoreFocus) => {
      closeMasterSearch(restoreFocus)
    },
  })

  const previousOpenGroupSearchIds = useRef<string[]>([])
  useEffect(() => {
    const newlyOpened = openGroupSearchIds.find((id) => !previousOpenGroupSearchIds.current.includes(id))
    previousOpenGroupSearchIds.current = openGroupSearchIds
    if (!newlyOpened) return
    const frame = requestAnimationFrame(() => {
      const input = [...document.querySelectorAll<HTMLInputElement>('[data-search-group-id]')].find(
        (element) => element.dataset.searchGroupId === newlyOpened,
      )
      input?.focus()
    })
    return () => cancelAnimationFrame(frame)
  }, [openGroupSearchIds])

  useEffect(() => {
    if (!masterSearchOpen) return
    const frame = requestAnimationFrame(() => masterSearchInputRef.current?.focus())
    return () => cancelAnimationFrame(frame)
  }, [masterSearchOpen])

  useEffect(() => {
    if (!drawerOpen) return
    const sidebar = sidebarRef.current
    if (!sidebar) return
    const focusableElements = () =>
      Array.from(
        sidebar.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((element) => element.getAttribute('aria-hidden') !== 'true')
    const first = focusableElements()[0]
    ;(first ?? sidebar).focus()
    const trapTab = (event: KeyboardEvent) => {
      if (event.key !== 'Tab') return
      const elements = focusableElements()
      if (elements.length === 0) {
        event.preventDefault()
        sidebar.focus()
        return
      }
      const activeIndex = elements.indexOf(document.activeElement as HTMLElement)
      if (event.shiftKey && activeIndex <= 0) {
        event.preventDefault()
        elements[elements.length - 1].focus()
      } else if (!event.shiftKey && (activeIndex < 0 || activeIndex === elements.length - 1)) {
        event.preventDefault()
        elements[0].focus()
      }
    }
    document.addEventListener('keydown', trapTab, true)
    return () => document.removeEventListener('keydown', trapTab, true)
  }, [drawerOpen])

  const enabledAccountIdList = enabledAccounts.map((account) => account.id)
  const statsQuery = useQuery({
    ...globalFolderStatsQueryOptions(enabledAccountIdList, 'inbox'),
    select: (response) => selectSidebarStats(response, enabledAccountIdList),
  })

  useDismissLayer({
    open: newGroupOpen,
    surfaceRef: newGroupFormRef,
    anchorRefs: [newGroupTrigger],
    onDismiss: () => {
      setNewGroupOpen(false)
      setNewGroupName('')
    },
    onEscape: () => cancelNewGroup(),
  })

  const unreadByAccount = statsQuery.data?.byAccount ?? new Map<string, { unread: number | null; exempt: boolean }>()
  const accountUnread = (accountId: string): number | null | undefined => {
    const entry = unreadByAccount.get(accountId)
    if (!entry) return statsQuery.data || statsQuery.isError ? null : undefined
    if (entry.unread === null && entry.exempt) return undefined
    return entry.unread
  }
  const allInboxUnread = statsQuery.data ? statsQuery.data.totalUnread : statsQuery.isError ? null : 0
  const memberships = useMemo(() => buildSidebarMemberships(accounts, groups), [accounts, groups])
  const masterIds = useMemo(() => accounts.map((account) => account.id), [accounts])
  const allMasterFoldersExpanded = masterIds.length > 0 && masterIds.every((id) => expandedAccounts.includes(id))
  const ungroupedIds = useMemo(
    () => accounts.filter((account) => !account.group_id || !memberships.has(account.group_id)).map((account) => account.id),
    [accounts, memberships],
  )
  const layoutSnapshot = layoutQuery.data
  const layoutReady = useMemo(
    () =>
      isSidebarLayoutReady({
        groupsReady: groupsQuery.isSuccess,
        accountsReady: accountsQuery.isSuccess,
        layoutSnapshot,
        groups,
        masterIds,
        ungroupedIds,
        memberships,
      }),
    [groupsQuery.isSuccess, accountsQuery.isSuccess, layoutSnapshot, groups, masterIds, ungroupedIds, memberships],
  )

  async function invalidateOrganization() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.groups }),
      queryClient.invalidateQueries({ queryKey: queryKeys.accounts }),
      queryClient.invalidateQueries({ queryKey: queryKeys.sidebarLayout }),
      queryClient.invalidateQueries({ queryKey: ['mail-core'] }),
    ])
  }

  async function saveLayout(layout: SidebarLayout) {
    if (layoutSaveInFlight.current) return
    if (!layoutReady || !layoutSnapshot) {
      setActionError('侧栏数据正在同步，请稍后重试')
      return
    }
    const membershipChanged = !sameMembership(currentLayout(), layout)
    layoutSaveInFlight.current = true
    setSavingLayout(true)
    setActionError('')
    try {
      await api.saveSidebarLayout({
        expected_revision: layoutSnapshot.revision,
        group_ids: layout.groupIds,
        master_account_ids: layout.masterIds,
        ungrouped_account_ids: layout.ungroupedIds,
        group_account_ids: layout.groupAccountIds,
      })
      if (membershipChanged) {
        useMailStore.setState((state) => ({ ...state, selectedKey: null, selectedIds: [] }))
        await resetGroupMailQueries()
      }
      await invalidateOrganization()
    } catch (error) {
      const status =
        error && typeof error === 'object' && 'status' in error ? (error as { status?: number }).status : undefined
      if (status === 409) {
        await invalidateOrganization()
        setActionError('侧栏已在其他窗口更新，数据已刷新；请重新操作')
      } else {
        setActionError(errorMessage(error, '保存侧栏顺序失败'))
      }
    } finally {
      layoutSaveInFlight.current = false
      setSavingLayout(false)
    }
  }

  function currentLayout(): SidebarLayout {
    return {
      groupIds: groups.map((group) => group.id),
      masterIds: masterIds.slice(),
      ungroupedIds: ungroupedIds.slice(),
      groupAccountIds: Object.fromEntries(memberships),
    }
  }

  async function createGroup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = newGroupName.trim()
    if (!name) return
    try {
      await api.createGroup({ name })
      setNewGroupName('')
      setNewGroupOpen(false)
      requestAnimationFrame(() => newGroupTrigger.current?.focus())
      await invalidateOrganization()
    } catch (error) {
      setActionError(errorMessage(error, '创建分组失败'))
    }
  }

  function cancelNewGroup() {
    setNewGroupOpen(false)
    setNewGroupName('')
    requestAnimationFrame(() => newGroupTrigger.current?.focus())
  }

  async function renameGroup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editingGroupId || renameSaveInFlight.current) return
    const name = editingGroupName.trim()
    if (!name) return
    renameSaveInFlight.current = true
    setSavingRename(true)
    try {
      const updated = await api.renameGroup(editingGroupId, name)
      if (view.type === 'group' && view.groupId === updated.id) {
        setView({ ...view, groupName: updated.name })
      }
      setEditingGroupId(null)
      setOpenMenuGroupId(null)
      requestAnimationFrame(() => groupMenuTrigger.current?.focus())
      await invalidateOrganization()
    } catch (error) {
      setActionError(errorMessage(error, '重命名分组失败'))
    } finally {
      renameSaveInFlight.current = false
      setSavingRename(false)
    }
  }

  async function deleteGroup(groupId: string, groupName: string) {
    if (!confirmAction(`删除分组“${groupName}”？账号和邮件会保留，并从该分组移出。`)) return
    try {
      await api.deleteGroup(groupId)
      if (view.type === 'group' && view.groupId === groupId) {
        setView({ type: 'allInbox' })
        setListFilter('all')
      }
      useMailStore.getState().removeSidebarGroupState(groupId)
      setOpenGroupSearchIds((current) => current.filter((id) => id !== groupId))
      setGroupSearchTerms((current) => {
        if (!(groupId in current)) return current
        const next = { ...current }
        delete next[groupId]
        return next
      })
      setOpenMenuGroupId(null)
      await invalidateOrganization()
    } catch (error) {
      setActionError(errorMessage(error, '删除分组失败'))
    }
  }

  async function resetOrder() {
    if (layoutSaveInFlight.current) return
    if (!layoutReady || !layoutSnapshot) {
      setActionError('侧栏数据正在同步，请稍后重试')
      return
    }
    layoutSaveInFlight.current = true
    setSavingLayout(true)
    try {
      await api.resetSidebarAccountOrder(layoutSnapshot.revision)
      await invalidateOrganization()
      setActionError('')
    } catch (error) {
      const status =
        error && typeof error === 'object' && 'status' in error ? (error as { status?: number }).status : undefined
      if (status === 409) {
        await invalidateOrganization()
        setActionError('侧栏已在其他窗口更新，数据已刷新；请重新操作')
      } else {
        setActionError(errorMessage(error, '恢复默认排序失败'))
      }
    } finally {
      layoutSaveInFlight.current = false
      setSavingLayout(false)
    }
  }

  async function resetGroupOrder(groupId: string) {
    if (layoutSaveInFlight.current) return
    if (!layoutReady || !layoutSnapshot) {
      setActionError('侧栏数据正在同步，请稍后重试')
      return
    }
    const current = currentLayout()
    const groupMembers = accounts.filter((account) => account.group_id === groupId)
    const defaultSortedIds = [...groupMembers].sort(compareAccounts).map((account) => account.id)
    const nextLayout: SidebarLayout = {
      ...current,
      groupAccountIds: { ...current.groupAccountIds, [groupId]: defaultSortedIds },
    }
    await saveLayout(nextLayout)
  }

  function toggleAccountFolderTrees(targetAccountIds: string[], expandParentContainer?: () => void) {
    if (targetAccountIds.length === 0) return
    useMailStore.getState().toggleSidebarAccountTrees(targetAccountIds)
    if (expandParentContainer) {
      expandParentContainer()
    }
  }

  function selectGlobalCategory(category: FavoriteCategory) {
    if (category === 'inbox') setView({ type: 'allInbox' })
    else setView({ type: 'favorite', category })
    setListFilter(category === 'unread' ? 'unread' : 'all')
  }

  function selectGroupCategory(groupId: string, groupName: string, category: FavoriteCategory) {
    setView({ type: 'group', groupId, groupName, category })
    setListFilter(category === 'unread' ? 'unread' : 'all')
  }

  function closeGroupSearch(groupId: string, restoreFocus = true) {
    setOpenGroupSearchIds((current) => current.filter((id) => id !== groupId))
    setGroupSearchTerms((current) => {
      if (!(groupId in current)) return current
      const next = { ...current }
      delete next[groupId]
      return next
    })
    if (restoreFocus) {
      requestAnimationFrame(() => {
        const trigger = [...document.querySelectorAll<HTMLButtonElement>('[data-search-toggle-group-id]')].find(
          (element) => element.dataset.searchToggleGroupId === groupId,
        )
        trigger?.focus()
      })
    }
  }

  function toggleGroupSearch(groupId: string) {
    if (openGroupSearchIds.includes(groupId)) {
      closeGroupSearch(groupId, true)
      return
    }
    setOpenGroupSearchIds((current) => (current.includes(groupId) ? current : [...current, groupId]))
  }

  function closeMasterSearch(restoreFocus = true) {
    setMasterSearchOpen(false)
    setMasterSearchTerm('')
    if (restoreFocus) {
      requestAnimationFrame(() => masterSearchTriggerRef.current?.focus())
    }
  }

  function toggleMasterSearch() {
    if (masterSearchOpen) {
      closeMasterSearch(true)
      return
    }
    setMasterSearchOpen(true)
  }

  function beginAccountDrag(
    event: DragEvent<HTMLDivElement>,
    accountId: string,
    groupId: string | null,
    sourceList: 'master' | 'group',
  ) {
    event.stopPropagation()
    if (!layoutReady || layoutSaveInFlight.current) {
      event.preventDefault()
      return
    }
    if ((event.target as HTMLElement).closest('[data-no-drag="true"]')) {
      event.preventDefault()
      return
    }
    dragPayload.current = { type: 'account', accountId, sourceGroupId: groupId, sourceList }
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', JSON.stringify(dragPayload.current))
  }

  function clearDropState() {
    dragPayload.current = null
    document.querySelectorAll('.tree-drop-target').forEach((element) => element.classList.remove('tree-drop-target'))
  }

  function suppressDragDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    event.stopPropagation()
    clearDropState()
  }

  function eventMatchesDrag(event: DragEvent<HTMLDivElement>): boolean {
    const current = dragPayload.current
    if (!current) return false
    try {
      const incoming = JSON.parse(event.dataTransfer.getData('text/plain')) as DragPayload
      return JSON.stringify(incoming) === JSON.stringify(current)
    } catch {
      return false
    }
  }

  function allowDrop(event: DragEvent<HTMLDivElement>) {
    if (!layoutReady || !dragPayload.current) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
    event.currentTarget.classList.add('tree-drop-target')
  }

  function makeLayoutWithAccountMove(
    payload: Extract<DragPayload, { type: 'account' }>,
    targetGroupId: string | null,
    targetAccountId?: string,
    targetList: 'master' | 'group' = 'group',
  ): SidebarLayout | null {
    if (targetAccountId === payload.accountId) return null
    const layout = currentLayout()
    if (targetList === 'master') {
      if (payload.sourceList === 'master') {
        if (!targetAccountId) return null
        layout.masterIds = moveBefore(layout.masterIds, payload.accountId, targetAccountId)
        return layout
      }
      if (!payload.sourceGroupId) return null
      layout.groupAccountIds[payload.sourceGroupId] = (layout.groupAccountIds[payload.sourceGroupId] || []).filter(
        (id) => id !== payload.accountId,
      )
      layout.ungroupedIds = moveBefore(layout.ungroupedIds, payload.accountId, targetAccountId)
      layout.masterIds = moveBefore(layout.masterIds, payload.accountId, targetAccountId)
      return layout
    }
    if (!targetGroupId) return null
    const targetMembers = layout.groupAccountIds[targetGroupId]
    if (!targetMembers) return null
    if (payload.sourceGroupId) {
      layout.groupAccountIds[payload.sourceGroupId] = (layout.groupAccountIds[payload.sourceGroupId] || []).filter(
        (id) => id !== payload.accountId,
      )
    } else {
      layout.ungroupedIds = layout.ungroupedIds.filter((id) => id !== payload.accountId)
    }
    layout.groupAccountIds[targetGroupId] = moveBefore(
      targetMembers.filter((id) => id !== payload.accountId),
      payload.accountId,
      targetAccountId,
    )
    return layout
  }

  async function dropAccountOn(
    event: DragEvent<HTMLDivElement>,
    targetGroupId: string | null,
    targetAccountId?: string,
    targetList: 'master' | 'group' = 'group',
  ) {
    event.preventDefault()
    event.stopPropagation()
    const validDrag = eventMatchesDrag(event)
    const payload = dragPayload.current
    clearDropState()
    if (!validDrag || !payload || payload.type !== 'account') return
    const layout = makeLayoutWithAccountMove(payload, targetGroupId, targetAccountId, targetList)
    if (layout) await saveLayout(layout)
  }

  async function dropGroupOn(event: DragEvent<HTMLDivElement>, targetGroupId: string) {
    event.preventDefault()
    event.stopPropagation()
    const validDrag = eventMatchesDrag(event)
    const payload = dragPayload.current
    clearDropState()
    if (!validDrag || !payload || payload.type !== 'group' || payload.groupId === targetGroupId) return
    const layout = currentLayout()
    layout.groupIds = moveBefore(layout.groupIds, payload.groupId, targetGroupId)
    await saveLayout(layout)
  }

  function onDragEnd() {
    clearDropState()
    void queryClient.invalidateQueries({ queryKey: queryKeys.accounts })
  }

  async function onDropListHeader(event: DragEvent<HTMLDivElement>) {
    if (masterSearchActive) {
      suppressDragDrop(event)
      return
    }
    if (!eventMatchesDrag(event)) {
      event.preventDefault()
      clearDropState()
      return
    }
    const payload = dragPayload.current
    if (!payload || payload.type !== 'account' || !payload.sourceGroupId) {
      event.preventDefault()
      clearDropState()
      return
    }
    await dropAccountOn(event, null, undefined, 'master')
  }

  function renderCategory(
    category: FavoriteCategory,
    label: string,
    Icon: typeof Inbox,
    scope: { type: 'all' } | { type: 'group'; id: string; name: string },
  ) {
    const key = scope.type === 'all' ? `all:${category}` : `group:${scope.id}:${category}`
    const expanded = expandedCategories.includes(key)
    const active = !codesOpen && !outboxOpen && (
      scope.type === 'all'
        ? (category === 'inbox' && view.type === 'allInbox' && listFilter === 'all') ||
          (view.type === 'favorite' && !view.accountId && view.category === category)
        : view.type === 'group' && view.groupId === scope.id && view.category === category)
    const availableAccounts =
      scope.type === 'all'
        ? visibleAccounts
        : orderedMembers(accounts, scope.id).filter((account) => account.sync_enabled !== false)
    const groupSearchTerm = scope.type === 'group' ? groupSearchTerms[scope.id] || '' : ''
    const categoryAccounts =
      scope.type === 'group' && groupSearchTerm.trim()
        ? availableAccounts.filter((account) => matchesAccountSearch(account, groupSearchTerm))
        : availableAccounts

    const accountRows = categoryAccounts.map((account) => {
      const unread = accountUnread(account.id)
      const activeAccount = !codesOpen && !outboxOpen && view.type === 'favorite' && view.category === category && view.accountId === account.id
      return (
        <div key={account.id} className="tree-category-account-row">
          <button
            type="button"
            className={`tree-nav-row tree-category-account ${activeAccount ? 'active' : ''}`}
            style={{ paddingLeft: '48px' }}
            title={account.email}
            onClick={() => {
              setView({ type: 'favorite', category, accountId: account.id, email: account.email })
              setListFilter(category === 'unread' ? 'unread' : 'all')
            }}
          >
            <span className="tree-disclosure-slot" aria-hidden="true" />
            <AccountIcon
              email={account.email}
              provider={account.provider}
              accountType={account.account_type}
              groupColor={account.group_color}
            />
            <span className="tree-label">{account.email}</span>
            {(category === 'inbox' || category === 'unread') && unread === null ? (
              <span className="side-count unread-badge unread-badge-unknown">-</span>
            ) : (category === 'inbox' || category === 'unread') && unread && unread > 0 ? (
              <span className="side-count unread-badge">
                <RollingNumber value={unread} />
              </span>
            ) : null}
          </button>
          <CopyAddress variant="icon" address={account.email} />
        </div>
      )
    })

    return (
      <div key={key} className="tree-category-block">
        <div className={`tree-category-heading ${active ? 'active' : ''}`} style={{ paddingLeft: '24px' }}>
          <button
            type="button"
            className="tree-disclosure"
            aria-label={expanded ? `折叠 ${label}` : `展开 ${label}`}
            aria-expanded={expanded}
            onClick={() => toggleExpandedCategory(key)}
          >
            {renderDisclosureIcon(expanded)}
          </button>
          <button
            data-ui={scope.type === 'all' ? 'SB13' : 'SB15'}
            type="button"
            className="tree-nav-row tree-category-row"
            aria-label={label}
            onClick={() =>
              scope.type === 'all' ? selectGlobalCategory(category) : selectGroupCategory(scope.id, scope.name, category)
            }
          >
            <Icon size={16} aria-hidden="true" />
            <span className="tree-label">{label}</span>
            {scope.type === 'all' && category === 'inbox' && allInboxUnread !== null && allInboxUnread > 0 ? (
              <span className="side-count unread-badge">
                <RollingNumber value={allInboxUnread} />
              </span>
            ) : null}
            {scope.type === 'all' && category === 'inbox' && allInboxUnread === null ? (
              <span className="side-count unread-badge unread-badge-unknown">-</span>
            ) : null}
          </button>
        </div>
        {expanded &&
          (IS_TEST_ENV ? (
            <div className="tree-category-accounts">{accountRows}</div>
          ) : (
            <motion.div
              className="tree-category-accounts"
              initial={{ opacity: 0, y: -3 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.14, ease: EASE_OUT_QUINT }}
            >
              {accountRows}
            </motion.div>
          ))}
      </div>
    )
  }

  function renderLocalFolder(
    kind: 'outbox' | 'codes',
    label: string,
    Icon: typeof Upload,
  ) {
    const key = kind === 'outbox' ? 'local:outbox' : 'local:codes'
    const open = kind === 'outbox' ? outboxOpen : codesOpen
    const filterId = kind === 'outbox' ? outboxAccountId : codesAccountId
    const expanded = expandedCategories.includes(key)
    const active = open && !filterId
    const onTitle = kind === 'outbox' ? openOutbox : openCodes
    const onAccount = kind === 'outbox' ? openOutboxAccount : openCodesAccount
    const accountRows = visibleAccounts.map((account) => {
      const activeAccount = open && filterId === account.id
      return (
        <div key={account.id} className="tree-category-account-row">
          <button
            type="button"
            className={`tree-nav-row tree-category-account ${activeAccount ? 'active' : ''}`}
            style={{ paddingLeft: '48px' }}
            title={account.email}
            onClick={() => onAccount(account.id)}
          >
            <span className="tree-disclosure-slot" aria-hidden="true" />
            <AccountIcon
              email={account.email}
              provider={account.provider}
              accountType={account.account_type}
              groupColor={account.group_color}
            />
            <span className="tree-label">{account.email}</span>
          </button>
          <CopyAddress variant="icon" address={account.email} />
        </div>
      )
    })
    return (
      <div key={key} className="tree-category-block">
        <div className={`tree-category-heading ${active ? 'active' : ''}`} style={{ paddingLeft: '24px' }}>
          <button
            type="button"
            className="tree-disclosure"
            aria-label={expanded ? `折叠 ${label}` : `展开 ${label}`}
            aria-expanded={expanded}
            onClick={() => toggleExpandedCategory(key)}
          >
            {renderDisclosureIcon(expanded)}
          </button>
          <button
            data-ui={kind === 'outbox' ? 'SB25' : 'SB26'}
            type="button"
            className="tree-nav-row tree-category-row"
            aria-label={label}
            aria-pressed={active}
            onClick={onTitle}
          >
            <Icon size={16} aria-hidden="true" />
            <span className="tree-label">{label}</span>
          </button>
        </div>
        {expanded &&
          (IS_TEST_ENV ? (
            <div className="tree-category-accounts">{accountRows}</div>
          ) : (
            <motion.div
              className="tree-category-accounts"
              initial={{ opacity: 0, y: -3 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.14, ease: EASE_OUT_QUINT }}
            >
              {accountRows}
            </motion.div>
          ))}
      </div>
    )
  }

  function renderAccount(
    account: (typeof accounts)[number],
    sourceList: 'master' | 'group',
    ownerGroupId: string | null,
    depth: number,
    dragDisabled = false,
  ) {
    const expanded = expandedAccounts.includes(account.id)
    const unread = accountUnread(account.id)
    const selected = !codesOpen && !outboxOpen && view.type === 'account' && view.accountId === account.id
    const targetContext = sourceList === 'master' ? 'master' : `group:${ownerGroupId}`
    return (
      <div
        key={`${targetContext}-${account.id}`}
        className="tree-account-block"
        draggable={!dragDisabled && !savingLayout && layoutReady}
        data-account-id={account.id}
        data-drop-list={targetContext}
        data-ui="SB10"
        onDragStart={(event) =>
          dragDisabled
            ? suppressDragDrop(event)
            : beginAccountDrag(event, account.id, sourceList === 'group' ? ownerGroupId : account.group_id || null, sourceList)
        }
        onDragEnd={onDragEnd}
        onDragOver={(event) => (dragDisabled ? suppressDragDrop(event) : allowDrop(event))}
        onDrop={(event) =>
          dragDisabled
            ? suppressDragDrop(event)
            : void dropAccountOn(event, sourceList === 'group' ? ownerGroupId : null, account.id, sourceList)
        }
      >
        <div className={`tree-account-row ${selected ? 'active' : ''}`} style={{ paddingLeft: `${depth * 24}px` }}>
          <button
            data-no-drag="true"
            type="button"
            className="tree-disclosure"
            aria-label={expanded ? `折叠 ${account.email}` : `展开 ${account.email}`}
            aria-expanded={expanded}
            onClick={() => toggleExpandedAccount(account.id)}
          >
            {renderDisclosureIcon(expanded)}
          </button>
          <button
            type="button"
            className="tree-account-select"
            title={account.email}
            aria-expanded={expanded}
            onClick={() => toggleExpandedAccount(account.id)}
          >
            <AccountIcon
              email={account.email}
              provider={account.provider}
              accountType={account.account_type}
              groupColor={account.group_color}
            />
            <span className="tree-label">{account.email}</span>
            {account.credential_state === 'invalid' && (
              <span
                className="tree-account-sync-error"
                role="img"
                aria-label="凭据已失效"
                title="凭据已失效，请重新授权或检查账户设置"
              >
                <AlertCircle size={14} />
              </span>
            )}
            {unread === null ? (
              <span className="side-count unread-badge unread-badge-unknown" aria-label="未读数未知">
                -
              </span>
            ) : unread && unread > 0 ? (
              <span className="side-count unread-badge">
                <RollingNumber value={unread} />
              </span>
            ) : null}
          </button>
          <CopyAddress variant="icon" address={account.email} />
        </div>
        {expanded && (
          <AccountFolders accountId={account.id} accountEmail={account.email} unreadCount={unread} account={account} />
        )}
      </div>
    )
  }

  const groupSections = groups.map((group) => {
    const members = orderedMembers(accounts, group.id).filter((account) => account.sync_enabled !== false)
    const searchOpen = openGroupSearchIds.includes(group.id)
    const searchTerm = groupSearchTerms[group.id] || ''
    const searchActive = searchTerm.trim().length > 0
    const groupUnread = members.reduce<number | null>((total, account) => {
      const entry = unreadByAccount.get(account.id)
      const count = entry?.unread
      if (count == null) {
        if (entry?.exempt) return total
        return null
      }
      if (total === null) return null
      return total + count
    }, 0)
    const groupMemberIds = members.map((m) => m.id)
    const allGroupFoldersExpanded =
      groupMemberIds.length > 0 && groupMemberIds.every((id) => expandedAccounts.includes(id))
    return (
      <SidebarGroupSection
        key={group.id}
        group={group}
        members={members}
        unreadCount={groupUnread}
        layoutReady={layoutReady}
        savingLayout={savingLayout}
        savingRename={savingRename}
        collapsed={!expandedGroups.includes(group.id) && !searchOpen}
        searchOpen={searchOpen}
        searchTerm={searchTerm}
        searchActive={searchActive}
        onToggleSearch={() => toggleGroupSearch(group.id)}
        onSearchTermChange={(value) => setGroupSearchTerms((current) => ({ ...current, [group.id]: value }))}
        onCloseSearch={(restoreFocus) => closeGroupSearch(group.id, restoreFocus)}
        active={view.type === 'group' && view.groupId === group.id}
        menuOpen={openMenuGroupId === group.id}
        editing={editingGroupId === group.id}
        editingName={editingGroupName}
        onToggle={() => toggleExpandedGroup(group.id)}
        allFoldersExpanded={allGroupFoldersExpanded}
        onToggleAllFolders={() => {
          toggleAccountFolderTrees(groupMemberIds, () => {
            if (!expandedGroups.includes(group.id)) {
              toggleExpandedGroup(group.id)
            }
          })
        }}
        onResetOrder={() => void resetGroupOrder(group.id)}
        onOpenMenu={(button) => {
          groupMenuTrigger.current = button
          setOpenMenuGroupId(openMenuGroupId === group.id ? null : group.id)
        }}
        onMenuClose={() => setOpenMenuGroupId(null)}
        onCloseEditing={(restoreFocus) => {
          setEditingGroupId(null)
          setEditingGroupName('')
          if (restoreFocus) {
            requestAnimationFrame(() => groupMenuTrigger.current?.focus())
          }
        }}
        onRenameStart={() => {
          setEditingGroupId(group.id)
          setEditingGroupName(group.name)
          setOpenMenuGroupId(null)
        }}
        onRenameName={setEditingGroupName}
        onRenameSubmit={renameGroup}
        onRenameCancel={() => {
          setEditingGroupId(null)
          requestAnimationFrame(() => groupMenuTrigger.current?.focus())
        }}
        onDelete={() => void deleteGroup(group.id, group.name)}
        onDragEnd={clearDropState}
        renderCategory={(category, label, Icon) =>
          renderCategory(category, label, Icon, { type: 'group', id: group.id, name: group.name })
        }
        onDragStart={(event) => {
          if (searchActive) {
            event.preventDefault()
            event.stopPropagation()
            return
          }
          if (!layoutReady || layoutSaveInFlight.current) {
            event.preventDefault()
            return
          }
          if ((event.target as HTMLElement).closest('[data-no-drag="true"]')) {
            event.preventDefault()
            return
          }
          event.stopPropagation()
          dragPayload.current = { type: 'group', groupId: group.id }
          event.dataTransfer.effectAllowed = 'move'
          event.dataTransfer.setData('text/plain', JSON.stringify(dragPayload.current))
        }}
        onDragOver={(event) => (searchActive ? suppressDragDrop(event) : allowDrop(event))}
        onDrop={(event) => {
          if (searchActive) {
            suppressDragDrop(event)
            return
          }
          if (dragPayload.current?.type === 'group') void dropGroupOn(event, group.id)
          else void dropAccountOn(event, group.id)
        }}
        renderAccount={(account) => renderAccount(account, 'group', group.id, 1, searchActive)}
      />
    )
  })

  return (
    <aside
      ref={sidebarRef}
      className="sidebar"
      aria-label="邮箱导航"
      role={drawerOpen ? 'dialog' : undefined}
      aria-modal={drawerOpen ? true : undefined}
      tabIndex={drawerOpen ? -1 : undefined}
    >
      <div className="sidebar-scroll tree-sidebar-scroll">
        <SenderPicker />
        {actionError && (
          <div className="tree-action-error" role="alert">
            <AlertCircle size={14} />
            <span>{actionError}</span>
            <button type="button" aria-label="关闭错误提示" onClick={() => setActionError('')}>
              <X size={14} />
            </button>
          </div>
        )}
        <section className="tree-section">
          <div className="tree-section-heading">
            <button
              type="button"
              className="tree-disclosure"
              aria-label={sidebarSections.allAccounts ? '折叠' : '展开'}
              aria-expanded={sidebarSections.allAccounts}
              onClick={() => toggleSidebarSection('allAccounts')}
            >
              {renderDisclosureIcon(sidebarSections.allAccounts)}
            </button>
            <button
              data-ui="SB12"
              type="button"
              className="tree-heading-main"
              aria-expanded={sidebarSections.allAccounts}
              onClick={() => toggleSidebarSection('allAccounts')}
            >
              <MailOpen size={16} aria-hidden="true" />
              <span className="tree-label">所有账号</span>
            </button>
          </div>
          {sidebarSections.allAccounts && (
            <>
              {renderLocalFolder('outbox', '本地发件箱', Upload)}
              {renderLocalFolder('codes', '验证码', ShieldCheck)}
            </>
          )}
          {sidebarSections.allAccounts &&
            (IS_TEST_ENV ? (
              <div>{CATEGORY_ITEMS.map(({ category, label, icon: Icon }) => renderCategory(category, label, Icon, { type: 'all' }))}</div>
            ) : (
              <motion.div
                initial={{ opacity: 0, y: -3 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.14, ease: EASE_OUT_QUINT }}
              >
                {CATEGORY_ITEMS.map(({ category, label, icon: Icon }) =>
                  renderCategory(category, label, Icon, { type: 'all' }),
                )}
              </motion.div>
            ))}
        </section>
        <section className="tree-section tree-groups-section" aria-label="邮箱分组">
          {groupSections}
          {newGroupOpen && (
            <form ref={newGroupFormRef} className="tree-inline-form" onSubmit={(event) => void createGroup(event)}>
              <input
                autoFocus
                aria-label="新分组名称"
                value={newGroupName}
                maxLength={128}
                onChange={(event) => setNewGroupName(event.target.value)}
                placeholder="新分组名称"
              />
              <button type="submit" aria-label="创建分组">
                <Plus size={16} />
              </button>
              <button type="button" aria-label="取消创建" onClick={cancelNewGroup}>
                <X size={15} />
              </button>
            </form>
          )}
        </section>
        <section className="tree-section">
          <div
            className="tree-section-heading tree-drop-zone"
            data-ui="SB16"
            data-drop-kind="master-list"
            onDragOver={(event) => (masterSearchActive ? suppressDragDrop(event) : allowDrop(event))}
            onDrop={(event) => void onDropListHeader(event)}
          >
            <button
              type="button"
              className="tree-disclosure"
              aria-label={masterSectionExpanded ? '折叠' : '展开'}
              aria-expanded={masterSectionExpanded}
              onClick={() => toggleSidebarSection('accountList')}
            >
              {renderDisclosureIcon(masterSectionExpanded)}
            </button>
            <button
              type="button"
              className="tree-heading-main"
              aria-expanded={masterSectionExpanded}
              onClick={() => toggleSidebarSection('accountList')}
            >
              <FolderIcon size={16} aria-hidden="true" />
              <span className="tree-label">账号列表</span>
            </button>
            <button
              data-ui="SB17"
              ref={masterSearchTriggerRef}
              type="button"
              className="tree-icon-action"
              aria-label={masterSearchOpen ? '关闭账号列表搜索' : '搜索账号列表'}
              aria-expanded={masterSearchOpen}
              title={masterSearchOpen ? '关闭搜索' : '搜索账号'}
              onClick={toggleMasterSearch}
            >
              <Search size={15} />
            </button>
            <button
              data-ui="SB18"
              ref={newGroupTrigger}
              type="button"
              className="tree-icon-action"
              aria-label="新建分组"
              title="新建分组"
              onClick={() => {
                setNewGroupOpen(true)
                setActionError('')
              }}
            >
              <FolderPlus size={16} />
            </button>
            <button
              data-ui="SB19"
              type="button"
              className="tree-icon-action"
              aria-label={allMasterFoldersExpanded ? '全部折叠账号列表目录' : '全部展开账号列表目录'}
              title={allMasterFoldersExpanded ? '全部折叠目录' : '全部展开目录'}
              onClick={() => {
                toggleAccountFolderTrees(masterIds, () => {
                  if (!masterSectionExpanded) {
                    toggleSidebarSection('accountList')
                  }
                })
              }}
            >
              {allMasterFoldersExpanded ? <ChevronsDownUp size={15} /> : <ChevronsUpDown size={15} />}
            </button>
            <button
              data-ui="SB20"
              type="button"
              className="tree-icon-action"
              aria-label="恢复默认排序"
              title="恢复默认排序"
              onClick={() => void resetOrder()}
            >
              <ArrowDownWideNarrow size={16} />
            </button>
          </div>
          {masterSectionExpanded && (
            <div
              className="tree-account-list"
              data-search-active={masterSearchActive}
              onDragOver={(event) => (masterSearchActive ? suppressDragDrop(event) : allowDrop(event))}
              onDrop={(event) => (masterSearchActive ? suppressDragDrop(event) : void onDropListHeader(event))}
            >
              {masterSearchOpen && (
                <div ref={masterSearchContainerRef} className="tree-account-search" data-no-drag="true">
                  <Search size={14} aria-hidden="true" />
                  <input
                    ref={masterSearchInputRef}
                    aria-label="搜索账号列表"
                    type="search"
                    value={masterSearchTerm}
                    placeholder="搜索邮箱或名称"
                    onChange={(event) => setMasterSearchTerm(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key !== 'Escape') return
                      event.preventDefault()
                      event.stopPropagation()
                      closeMasterSearch(true)
                    }}
                  />
                  {masterSearchTerm && (
                    <button
                      type="button"
                      aria-label="清除账号列表搜索"
                      title="清除搜索"
                      onClick={() => {
                        setMasterSearchTerm('')
                        requestAnimationFrame(() => masterSearchInputRef.current?.focus())
                      }}
                    >
                      <X size={14} />
                    </button>
                  )}
                </div>
              )}
              {(groupsQuery.isLoading || accountsQuery.isLoading || layoutQuery.isLoading) && (
                <div className="tree-loading" style={{ paddingLeft: '24px' }}>
                  正在加载账户…
                </div>
              )}
              {(groupsQuery.error || accountsQuery.error || layoutQuery.error) && (
                <div className="tree-load-error" role="alert" style={{ paddingLeft: '24px' }}>
                  <span>
                    {errorMessage(accountsQuery.error || groupsQuery.error || layoutQuery.error, '账户加载失败')}
                  </span>
                  <button
                    className="tree-retry"
                    type="button"
                    onClick={() => {
                      void groupsQuery.refetch()
                      void accountsQuery.refetch()
                      void layoutQuery.refetch()
                    }}
                  >
                    重试
                  </button>
                </div>
              )}
              {statsQuery.error && (
                <div className="tree-folder-status" role="status" style={{ paddingLeft: '24px' }}>
                  未读统计暂不可用：{errorMessage(statsQuery.error, '统计加载失败')}{' '}
                  <button className="tree-retry" type="button" onClick={() => void statsQuery.refetch()}>
                    重试统计
                  </button>
                </div>
              )}
              {masterSearchActive && filteredMasterAccounts.length === 0 && (
                <div className="tree-no-search-results">未找到匹配账号</div>
              )}
              {filteredMasterAccounts.map((account) =>
                renderAccount(account, 'master', account.group_id || null, 1, masterSearchActive),
              )}
            </div>
          )}
        </section>
      </div>
      <div className="sidebar-footer">
        <button
          data-ui="SB11"
          className="footer-btn"
          onClick={() => {
            closeMobileSidebar()
            openSettings()
          }}
        >
          <Settings size={17} />
          <span>设置</span>
        </button>
      </div>
    </aside>
  )
}

export default memo(Sidebar)
