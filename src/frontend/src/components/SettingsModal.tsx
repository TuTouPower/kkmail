import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Folder, Inbox, LoaderCircle, Monitor, Moon, PanelLeft, Pencil, Plus, RefreshCw, Search, Settings as SettingsIcon, Sun, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type Ref } from 'react'
import { api, type AccountSummary, type SyncPlanOut } from '../api/client'
import { syncPlanFailureDetail, waitForSyncPlan } from '../api/sync'
import { maintenanceScope } from '../lib/viewScope'
import { newSyncClientRequestId } from '../lib/syncClientId'
import { fetchAccounts, fetchGroups, queryKeys, resetGroupMailQueries, resetMailListQueries } from '../api/queries'
import { fetchAllowedSenders, removeAllowedSender } from '../api/mailCore'
import { checkBrowserTranslation, type BrowserTranslationCheck } from '../lib/browserTranslation'
import { useMailStore } from '../store/mailStore'
import { formatShortcut, getDefaultShortcut } from '../lib/ui_shortcut'
import { confirmAction, errorMessage } from '../lib/actions'
import { useIsWide } from '../lib/viewport'
import AccountIcon from './AccountIcon'
import CopyAddress from './CopyAddress'
import AccountDialog from './settings_account_form'
import { Select, Combobox } from '../design-system/Select'
type Section = 'accounts' | 'groups' | 'general'
type Scope = Section | 'translation' | 'allowedSenders' | 'password'
const BATCH_CONCURRENCY = 4
type Feedback = { message: string; error?: boolean }
const providers: Record<string, string> = { imap: 'IMAP', graph: 'Microsoft Graph' }
type HealthState = 'invalid' | 'paused' | 'unreachable' | 'degraded' | 'syncing' | 'idle'
const healthLabels: Record<HealthState, string> = { invalid: '认证失败', paused: '已暂停·探测失败', unreachable: '网络不可达', degraded: '网络异常·重试中', syncing: '同步中', idle: '空闲', }
const healthIsError = (state: HealthState) => state === 'invalid' || state === 'paused' || state === 'unreachable' || state === 'degraded'
function accountHealth(account: AccountSummary): HealthState {
  if (account.credential_state === 'invalid') return 'invalid'
  if (account.sync_enabled === false && account.connectivity_state === 'unreachable') return 'paused'
  if (account.connectivity_state === 'unreachable') return 'unreachable'
  if (account.connectivity_state === 'degraded') return 'degraded'
  if (account.sync_activity === 'syncing') return 'syncing'
  return 'idle'
}
const accountDomain = (email: string) => email.slice(email.lastIndexOf('@') + 1).trim().toLowerCase()
function Status({ value }: { value?: Feedback }) {
  if (!value) return null
  return <div className={`settings-feedback${value.error ? ' is-error' : ''}`} role={value.error ? 'alert' : 'status'}>{value.message}</div>
}
export default function SettingsPage({ sidebarToggleRef, oauthReturn = false, onOAuthReturnConsumed, }: {
  sidebarToggleRef?: Ref<HTMLButtonElement>
  oauthReturn?: boolean
  onOAuthReturnConsumed?: () => void
} = {}) {
  const theme = useMailStore(s => s.theme)
  const setTheme = useMailStore(s => s.setTheme)
  const mailBodyDarkMode = useMailStore(s => s.mailBodyDarkMode ?? 'smart')
  const setMailBodyDarkMode = useMailStore(s => s.setMailBodyDarkMode)
  const accountIconMode = useMailStore(s => s.accountIconMode)
  const setAccountIconMode = useMailStore(s => s.setAccountIconMode)
  const uiReferenceEnabled = useMailStore(s => s.uiReferenceEnabled ?? true)
  const setUiReferenceEnabled = useMailStore(s => s.setUiReferenceEnabled)
  const uiReferenceShortcut = useMailStore(s => s.uiReferenceShortcut)
  const setUiReferenceShortcut = useMailStore(s => s.setUiReferenceShortcut)
  const closeSettings = useMailStore(s => s.closeSettings)
  const sidebarCollapsed = useMailStore(s => s.sidebarCollapsed)
  const toggleSidebar = useMailStore(s => s.toggleSidebar)
  const mobileSidebarOpen = useMailStore(s => s.mobileSidebarOpen)
  const toggleMobileSidebar = useMailStore(s => s.toggleMobileSidebar)
  const wide = useIsWide()
  const qc = useQueryClient()
  const accountsQuery = useQuery({ queryKey: queryKeys.accounts, queryFn: fetchAccounts })
  const groupsQuery = useQuery({ queryKey: queryKeys.groups, queryFn: fetchGroups })
  const settingsQuery = useQuery({ queryKey: queryKeys.settings, queryFn: async () => { const res = await api.getSettings(); return { settings: res.settings, translationApiKeyConfigured: Boolean(res.translation_api_key_configured) } } })
  const accounts = accountsQuery.data || []
  const groups = groupsQuery.data || []
  const [section, setSection] = useState<Section>('accounts')
  const [feedback, setFeedback] = useState<Partial<Record<Scope, Feedback>>>({})
  const [pendingScopes, setPendingScopes] = useState<Partial<Record<Scope, boolean>>>({})
  const pendingRef = useRef<Set<Scope>>(new Set())
  const pendingAccounts = !!pendingScopes.accounts
  const pendingGroups = !!pendingScopes.groups
  const pendingGeneral = !!pendingScopes.general
  const pendingTranslation = !!pendingScopes.translation
  const pendingAllowedSenders = !!pendingScopes.allowedSenders
  const pendingPassword = !!pendingScopes.password
  const allowedSendersQuery = useQuery({ queryKey: ['allowed-senders'], queryFn: ({ signal }) => fetchAllowedSenders(signal), enabled: section === 'general', })
  const allowedSenders = allowedSendersQuery.data || []
  const handleRemoveSender = async (senderId: string, email: string) => {
    if (!confirmAction(`移除发件人 ${email} 的自动放行？再次打开相关邮件将恢复拦截。`)) return
    if (pendingRef.current.has('allowedSenders')) return
    setScopePending('allowedSenders', true)
    try {
      await removeAllowedSender(senderId)
      setFeedback(current => { const next = { ...current }; delete next.allowedSenders; return next })
      await qc.cancelQueries({ queryKey: ['detail'] })
      qc.removeQueries({ queryKey: ['detail'] })
      await qc.invalidateQueries({ queryKey: ['allowed-senders'] })
    } catch (err) {
      report('allowedSenders', errorMessage(err, '移除失败'), true)
    } finally {
      setScopePending('allowedSenders', false)
    }
  }
  const [addOpen, setAddOpen] = useState(false)
  const [editingAccount, setEditingAccount] = useState<AccountSummary | null>(null)
  const [search, setSearch] = useState('')
  const [groupFilter, setGroupFilter] = useState('all')
  const [stateFilter, setStateFilter] = useState('all')
  const [domainFilter, setDomainFilter] = useState('all')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [bulkGroup, setBulkGroup] = useState('')
  const [groupSearch, setGroupSearch] = useState('')
  const [groupName, setGroupName] = useState('')
  const [editingGroup, setEditingGroup] = useState<string | null>(null)
  const [rename, setRename] = useState('')
  const [generalDraft, setGeneralDraft] = useState<Record<string, string>>({})
  const [translationDraft, setTranslationDraft] = useState<Record<string, string>>({})
  const [translationApiKeyDraft, setTranslationApiKeyDraft] = useState('')
  const [translationCheck, setTranslationCheck] = useState<BrowserTranslationCheck | null>(null)
  const [translationChecking, setTranslationChecking] = useState(false)
  const translationCheckGenerationRef = useRef(0)
  const translationCheckTerminalRef = useRef(false)
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const selectAllRef = useRef<HTMLInputElement>(null)
  const groupInputRef = useRef<HTMLInputElement>(null)
  const saved = settingsQuery.data?.settings || {}
  const translationApiKeyConfigured = Boolean(settingsQuery.data?.translationApiKeyConfigured)
  const timezone = generalDraft.app_timezone ?? saved.app_timezone ?? ''
  const timeoutSeconds = generalDraft.mail_fetch_timeout_seconds ?? saved.mail_fetch_timeout_seconds ?? ''
  const translation = {
    enabled: translationDraft.translation_enabled ?? saved.translation_enabled ?? '0',
    engine: translationDraft.translation_engine ?? saved.translation_engine ?? 'auto',
    provider: translationDraft.translation_provider ?? saved.translation_provider ?? 'openai',
    allowPrivateHosts: translationDraft.translation_allow_private_hosts ?? saved.translation_allow_private_hosts ?? '0',
    endpoint: translationDraft.translation_endpoint ?? saved.translation_endpoint ?? '',
    model: translationDraft.translation_model ?? saved.translation_model ?? '',
    maxChars: translationDraft.translation_max_chars ?? saved.translation_max_chars ?? '20000',
    timeoutS: translationDraft.translation_timeout_s ?? saved.translation_timeout_s ?? '30',
  }
  const query = search.trim().toLowerCase()
  const domains = [...new Set(accounts.map(account => accountDomain(account.email)).filter(Boolean))].sort((a, b) => a.localeCompare(b))
  const filtered = accounts.filter(a =>
    (!query || `${a.email} ${providers[a.provider] || a.provider} ${a.group_name || '未分组'} ${(a.recipient_addresses || []).join(' ')}`.toLowerCase().includes(query)) &&
    (groupFilter === 'all' || (groupFilter === 'ungrouped' ? !a.group_id : a.group_id === groupFilter)) &&
    (stateFilter === 'all' || (stateFilter === 'enabled' ? a.sync_enabled !== false : stateFilter === 'disabled' ? a.sync_enabled === false : accountHealth(a) === stateFilter)) &&
    (domainFilter === 'all' || accountDomain(a.email) === domainFilter),
  )
  const selectedAccounts = accounts.filter(a => selected.has(a.id))
  const filteredSelected = filtered.filter(a => selected.has(a.id)).length
  const allSelected = filtered.length > 0 && filteredSelected === filtered.length
  const accountDialogOpen = addOpen || editingAccount !== null
  useEffect(() => { if (selectAllRef.current) selectAllRef.current.indeterminate = filteredSelected > 0 && !allSelected }, [filteredSelected, allSelected])
  useEffect(() => {
    const hasOAuthReturn = oauthReturn || (typeof window !== 'undefined' && window.location.hash === '#oauth-return')
    if (!hasOAuthReturn || typeof api.getActiveOAuthFlow !== 'function' || accountsQuery.isPending) return
    const loadedAccounts = accountsQuery.data || []
    let cancelled = false
    void api.getActiveOAuthFlow().then(res => {
      if (cancelled || !res?.flow) return
      setSection('accounts')
      if (res.flow.intent === 'create') {
        setEditingAccount(null)
        setAddOpen(true)
      } else if (res.flow.account_id) {
        const target = loadedAccounts.find(a => a.id === res.flow?.account_id)
        if (target) {
          setAddOpen(false)
          setEditingAccount(target)
        }
      }
    }).catch(() => {}).finally(() => {
      if (cancelled) return
      if (typeof window !== 'undefined' && window.location.hash === '#oauth-return') { window.history?.replaceState?.(null, '', `${window.location.pathname}${window.location.search}`) }
      onOAuthReturnConsumed?.()
    })
    return () => { cancelled = true }
  }, [accountsQuery.isPending, accountsQuery.data, oauthReturn, onOAuthReturnConsumed])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape' && !event.defaultPrevented && !accountDialogOpen) closeSettings() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [closeSettings, accountDialogOpen])
  function report(scope: Scope, message: string, error = false) {
    setFeedback(current => ({ ...current, [scope]: { message, error } }))
  }
  function setScopePending(scope: Scope, value: boolean) {
    if (value) pendingRef.current.add(scope)
    else pendingRef.current.delete(scope)
    setPendingScopes(current => ({ ...current, [scope]: value }))
  }
  async function run<T,>(scope: Scope, label: string, fn: () => Promise<T>, success: string | ((result: T) => string) = `${label}成功`) {
    if (pendingRef.current.has(scope)) return { ok: false as const }
    setScopePending(scope, true)
    report(scope, `${label}…`)
    try {
      const data = await fn()
      report(scope, typeof success === 'function' ? success(data) : success)
      return { ok: true as const, data }
    } catch (error) {
      report(scope, errorMessage(error, `${label}失败`), true)
      return { ok: false as const }
    } finally {
      setScopePending(scope, false)
    }
  }
  async function refreshOrganization() {
    await qc.invalidateQueries({ queryKey: queryKeys.accounts })
    await Promise.all([
      qc.invalidateQueries({ queryKey: queryKeys.groups }),
      qc.invalidateQueries({ queryKey: queryKeys.sidebarLayout }),
      qc.invalidateQueries({ queryKey: ['mail-core'], predicate: query => query.queryKey[1] !== 'stats' }),
    ])
    if (qc.getQueryData<AccountSummary[]>(queryKeys.accounts)?.length) { await qc.invalidateQueries({ queryKey: queryKeys.stats }) }
  }
  async function moveAccount(account: AccountSummary, groupId: string) {
    await api.updateAccount(account.id, groupId ? { group_id: groupId } : { clear_group: true })
    if ((account.group_id ?? '') !== groupId) {
      useMailStore.setState({ selectedKey: null, selectedIds: [] })
      await resetGroupMailQueries()
    }
  }
  async function batch(action: 'move' | 'enable' | 'disable') {
    const labels = { move: '移动分组', enable: '启用同步', disable: '暂停同步' }
    const targets = selectedAccounts
    const result = await run('accounts', labels[action], async () => {
      const failed: Array<{ id: string; message: string }> = []
      let completed = 0
      let nextIndex = 0
      async function worker() {
        while (nextIndex < targets.length) {
          const account = targets[nextIndex]
          nextIndex += 1
          try {
            if (action === 'move') await moveAccount(account, bulkGroup)
            else await api.updateAccount(account.id, { sync_enabled: action === 'enable' })
          } catch (error) {
            failed.push({ id: account.id, message: `${account.email}：${errorMessage(error)}` })
          } finally {
            completed += 1
            if (targets.length > 1) report('accounts', `${labels[action]}中 ${completed}/${targets.length}…`)
          }
        }
      }
      await Promise.all(Array.from({ length: Math.min(BATCH_CONCURRENCY, targets.length) }, () => worker()))
      setSelected(new Set(failed.map(item => item.id)))
      await refreshOrganization()
      return { failed, count: targets.length }
    }, data => `${data.count - data.failed.length} 个成功，${data.failed.length} 个失败`)
    if (result.ok && result.data.failed.length) {
      report('accounts', `${result.data.count - result.data.failed.length} 个成功，${result.data.failed.length} 个失败\n${result.data.failed.map(item => item.message).join('\n')}`, true)
    }
  }
  async function deleteAccount(account: AccountSummary) {
    if (!confirmAction(`删除账户 ${account.email}？此操作会删除本地关联邮件，不会删除邮箱服务商上的邮件。`)) return
    await run('accounts', '删除账户', async () => {
      await api.deleteAccount(account.id)
      await qc.invalidateQueries({ queryKey: queryKeys.accounts })
      setSelected(current => new Set([...current].filter(id => id !== account.id)))
      const state = useMailStore.getState()
      if ('accountId' in state.view && state.view.accountId === account.id) { useMailStore.setState({ view: { type: 'allInbox' }, search: '', listFilter: 'all' }) }
      useMailStore.setState({ selectedKey: null, selectedIds: [] })
      if (accounts.length === 1) qc.setQueryData(queryKeys.stats, { totalUnread: 0, byAccount: new Map<string, number | null>() })
      else await qc.resetQueries({ queryKey: queryKeys.stats })
      await resetMailListQueries()
      await refreshOrganization()
    }, '已删除')
  }
  const [syncAllRunning, setSyncAllRunning] = useState(false)
  const [syncingAccountIds, setSyncingAccountIds] = useState<ReadonlySet<string>>(new Set())
  async function awaitImmediateSync(submit: () => Promise<SyncPlanOut>): Promise<void> {
    if (pendingRef.current.has('accounts')) return
    setScopePending('accounts', true)
    try {
      const plan = await submit()
      const { plan: finalPlan } = await waitForSyncPlan(plan)
      const failure = syncPlanFailureDetail(finalPlan)
      if (failure) throw new Error(failure)
      await qc.invalidateQueries({ queryKey: queryKeys.accounts })
    } catch (error) {
      report('accounts', errorMessage(error, '立即同步失败'), true)
    } finally {
      setScopePending('accounts', false)
    }
  }
  async function syncAllNow() {
    setSyncAllRunning(true)
    try {
      await awaitImmediateSync(async () => api.createSyncIntent({ client_request_id: newSyncClientRequestId(), trigger: 'manual', scope: maintenanceScope() }))
    } finally {
      setSyncAllRunning(false)
    }
  }
  async function syncAccountNow(account: AccountSummary) {
    setSyncingAccountIds((current) => new Set(current).add(account.id))
    try {
      await awaitImmediateSync(async () => api.createSyncIntent({ client_request_id: newSyncClientRequestId(), trigger: 'manual', scope: maintenanceScope(account.id) }))
    } finally {
      setSyncingAccountIds((current) => {
        const next = new Set(current)
        next.delete(account.id)
        return next
      })
    }
  }
  const [bulkSyncRunning, setBulkSyncRunning] = useState(false)
  async function syncSelectedNow() {
    const targets = selectedAccounts.filter((account) => account.sync_enabled !== false)
    if (!targets.length) return
    if (pendingRef.current.has('accounts')) return
    setBulkSyncRunning(true)
    setScopePending('accounts', true)
    const submitted: Array<{ account: AccountSummary; plan: SyncPlanOut }> = []
    const failed: Array<{ id: string; message: string }> = []
    try {
      let nextIndex = 0
      async function worker() {
        while (nextIndex < targets.length) {
          const account = targets[nextIndex]
          nextIndex += 1
          try {
            const plan = await api.createSyncIntent({ client_request_id: newSyncClientRequestId(), trigger: 'manual', scope: maintenanceScope(account.id), })
            submitted.push({ account, plan })
          } catch (error) {
            failed.push({ id: account.id, message: `${account.email}：${errorMessage(error)}` })
          }
        }
      }
      await Promise.all(Array.from({ length: Math.min(BATCH_CONCURRENCY, targets.length) }, () => worker()))
      if (submitted.length) {
        const settled = await Promise.all(submitted.map(async (item) => ({ item, result: await waitForSyncPlan(item.plan) })),)
        for (const { item, result } of settled) {
          const failure = syncPlanFailureDetail(result.plan)
          if (failure) { failed.push({ id: item.account.id, message: `${item.account.email}：${failure}` }) }
        }
      }
      setSelected(new Set(failed.map((item) => item.id)))
      if (failed.length) { report('accounts', failed.map((item) => item.message).join('\n'), true) } else { await qc.invalidateQueries({ queryKey: queryKeys.accounts }) }
    } catch (error) {
      const unresolved = submitted.filter((item) => !failed.some((entry) => entry.id === item.account.id))
      setSelected(new Set([...failed.map((item) => item.id), ...unresolved.map((item) => item.account.id)]))
      report('accounts', errorMessage(error, '立即同步失败'), true)
    } finally {
      setScopePending('accounts', false)
      setBulkSyncRunning(false)
    }
  }
  async function toggleSyncPreference(account: AccountSummary) {
    if (pendingRef.current.has('accounts')) return
    setScopePending('accounts', true)
    try {
      await api.updateAccount(account.id, { sync_enabled: account.sync_enabled === false })
      await refreshOrganization()
    } catch (error) {
      report('accounts', errorMessage(error, '更新同步偏好失败'), true)
    } finally {
      setScopePending('accounts', false)
    }
  }
  function showGroupAccounts(id: string) {
    setSearch('')
    setGroupFilter(id)
    setStateFilter('all')
    setDomainFilter('all')
    setSelected(new Set())
    setSection('accounts')
  }
  function runTranslationCheck() {
    const generation = translationCheckGenerationRef.current + 1
    translationCheckGenerationRef.current = generation
    translationCheckTerminalRef.current = false
    setTranslationChecking(true)
    setTranslationCheck({ supported: true, apiPresent: true, availability: 'checking', sample: '', translated: null, message: '正在检查浏览器翻译…', })
    void checkBrowserTranslation(progress => {
      if (translationCheckGenerationRef.current !== generation || translationCheckTerminalRef.current) return
      const percent = Math.round((progress.total ? progress.loaded / progress.total : progress.loaded) * 100)
      setTranslationCheck(current => current ? { ...current, message: `正在下载语言包 ${percent}%…` } : current)
    }).then(result => {
      if (translationCheckGenerationRef.current !== generation) return
      translationCheckTerminalRef.current = true
      setTranslationCheck(result)
    }).finally(() => {
      if (translationCheckGenerationRef.current === generation) setTranslationChecking(false)
    })
  }
  return (
    <section className="settings-page" aria-label="应用设置">
      <div className="settings-page-body">
        <nav data-ui="ST04" className="settings-nav" aria-label="设置分类">
          <div className="settings-nav-header">
            <button
              ref={sidebarToggleRef}
              data-ui="ST01"
              data-testid="sidebar-toggle"
              type="button"
              className="sidebar-expand-btn settings-icon-button"
              title={wide ? (sidebarCollapsed ? '展开侧栏' : '收起侧栏') : (mobileSidebarOpen ? '关闭导航' : '打开导航')}
              aria-label={wide ? (sidebarCollapsed ? '展开侧栏' : '收起侧栏') : (mobileSidebarOpen ? '关闭导航' : '打开导航')}
              aria-expanded={wide ? !sidebarCollapsed : mobileSidebarOpen}
              onClick={wide ? toggleSidebar : toggleMobileSidebar}
            >
              <PanelLeft size={18} />
            </button>
            <span className="settings-nav-title">设置</span>
          </div>
          <span className="settings-nav-caption">邮箱管理</span>
          <button data-ui="ST10" type="button" className="settings-nav-item" aria-current={section === 'accounts' ? 'page' : undefined} onClick={() => setSection('accounts')}><Inbox size={16} />账户管理</button>
          <button data-ui="ST11" type="button" className="settings-nav-item" aria-current={section === 'groups' ? 'page' : undefined} onClick={() => setSection('groups')}><Folder size={16} />分组管理</button>
          <span className="settings-nav-caption">应用</span>
          <button data-ui="ST12" type="button" className="settings-nav-item" aria-current={section === 'general' ? 'page' : undefined} onClick={() => setSection('general')}><SettingsIcon size={16} />通用</button>
        </nav>
        <div className={`settings-content settings-content-${section}`}>
          {section === 'accounts' && <>
            <div className="settings-section-head"><div><h1>账户管理</h1></div></div>
            {accountsQuery.isError && <div className="settings-feedback is-error" role="alert">加载账户失败：{errorMessage(accountsQuery.error)} <button type="button" className="settings-text-button" onClick={() => void accountsQuery.refetch()}>重试</button></div>}
            {groupsQuery.isError && <div className="settings-feedback is-error" role="alert">加载分组失败：{errorMessage(groupsQuery.error)} <button type="button" className="settings-text-button" onClick={() => void groupsQuery.refetch()}>重试</button></div>}
            <div className="settings-accounts-first-row">
              <div className="settings-summary"><span>账户总数 <strong>{accountsQuery.isPending ? '—' : accounts.length}</strong></span><span>已显示 <strong>{accountsQuery.isPending ? '—' : filtered.length}</strong></span><span>已同步 <strong>{accountsQuery.isPending ? '—' : accounts.filter(a => a.sync_enabled !== false).length}</strong></span><span>已暂停同步 <strong>{accountsQuery.isPending ? '—' : accounts.filter(a => a.sync_enabled === false).length}</strong></span></div>
              <div className="settings-accounts-actions">
                <button data-ui="ST14" type="button" className="settings-button is-primary" onClick={() => { setEditingAccount(null); setAddOpen(true) }} disabled={pendingAccounts}><Plus size={15} />添加账户</button>
                <button data-ui="ST15" type="button" className="settings-button" disabled={pendingAccounts || accountsQuery.isPending || accountsQuery.isError} onClick={() => void syncAllNow()}><RefreshCw size={14} className={syncAllRunning ? 'spin' : ''} />立即同步</button>
              </div>
              <div className="settings-toolbar">
                <label className="settings-search"><Search size={15} /><input type="search" aria-label="搜索账户" placeholder="搜索邮箱、域名、服务商或分组" value={search} onChange={event => setSearch(event.target.value)} /></label>
                <Select ariaLabel="按分组筛选" value={groupFilter} onChange={setGroupFilter} disabled={groupsQuery.isError} options={[{ value: 'all', label: '所有分组' }, { value: 'ungrouped', label: '未分组' }, ...groups.map(group => ({ value: group.id, label: group.name }))]} />
                <Select ariaLabel="按同步状态筛选" value={stateFilter} onChange={setStateFilter} options={[{ value: 'all', label: '全部状态' }, { value: 'enabled', label: '已启用同步' }, { value: 'disabled', label: '已暂停同步' }, { value: 'invalid', label: '认证失败' }, { value: 'paused', label: '已暂停·探测失败' }, { value: 'unreachable', label: '网络不可达' }, { value: 'degraded', label: '网络异常·重试中' }, { value: 'syncing', label: '同步中' }, { value: 'idle', label: '空闲' }]} />
                <Select ariaLabel="按邮箱域名筛选" value={domainFilter} onChange={setDomainFilter} options={[{ value: 'all', label: '所有域名' }, ...domains.map(domain => ({ value: domain, label: domain }))]} />
              </div>
            </div>
            {selectedAccounts.length > 0 && <div className="settings-bulk-bar" aria-label="批量账户操作">
              <strong>已选 {selectedAccounts.length} 个账户</strong><Select ariaLabel="批量移动分组" value={bulkGroup} onChange={setBulkGroup} disabled={pendingAccounts || groupsQuery.isError} options={[{ value: '', label: '移至未分组' }, ...groups.map(group => ({ value: group.id, label: group.name }))]} />
              <button className="settings-button" type="button" disabled={pendingAccounts || groupsQuery.isError} onClick={() => void batch('move')}>移动分组</button>
              <button className="settings-button" type="button" disabled={pendingAccounts} onClick={() => void syncSelectedNow()}><RefreshCw size={14} className={bulkSyncRunning ? 'spin' : ''} />立即同步</button>
              <button className="settings-button" type="button" disabled={pendingAccounts} onClick={() => void batch('enable')}>启用同步</button>
              <button className="settings-button" type="button" disabled={pendingAccounts} onClick={() => void batch('disable')}>暂停同步</button>
              <button className="settings-text-button" type="button" disabled={pendingAccounts} onClick={() => setSelected(new Set())}>取消选择</button>
            </div>}
            <Status value={feedback.accounts} />
            <div className="settings-account-table" role="region" aria-label="账户列表" aria-busy={accountsQuery.isPending || pendingAccounts}>
              <div className="settings-account-head"><input ref={selectAllRef} type="checkbox" aria-label="选择当前筛选的全部账户" checked={allSelected} disabled={pendingAccounts || !filtered.length} onChange={event => setSelected(current => {
                const next = new Set(current)
                filtered.forEach(account => event.target.checked ? next.add(account.id) : next.delete(account.id))
                return next
              })} /><span>账户 · {filtered.length}</span><span>所属分组</span><span>同步状态</span><span>同步开关</span><span>操作</span></div>
              <div className="settings-account-rows">
                {accountsQuery.isPending ? <div className="settings-empty"><LoaderCircle size={20} className="settings-spin" />正在加载账户…</div> : filtered.map(account => <div className="settings-account-row" key={account.id}>
                  <input type="checkbox" aria-label={`选择 ${account.email}`} checked={selected.has(account.id)} disabled={pendingAccounts} onChange={event => setSelected(current => {
                    const next = new Set(current)
                    if (event.target.checked) next.add(account.id)
                    else next.delete(account.id)
                    return next
                  })} />
                  <div className="settings-account-identity"><AccountIcon email={account.email} provider={account.provider} accountType={account.account_type} groupColor={account.group_color} /><div><strong title={account.email}><CopyAddress address={account.email} className="settings-copy-email">{account.email}</CopyAddress></strong><small>{providers[account.provider] || account.provider}{account.group_name ? ` · ${account.group_name}` : ''}</small></div></div>
                  <Select ariaLabel={`移动 ${account.email}`} value={account.group_id ?? ''} disabled={pendingAccounts || !groupsQuery.isSuccess} onChange={groupId => {
                    void run('accounts', '移动账号', async () => { await moveAccount(account, groupId); await refreshOrganization() }, '账号分组已更新')
                  }} options={[{ value: '', label: '不加入分组' }, ...groups.map(group => ({ value: group.id, label: group.name }))]} />
                  <span className={`settings-sync-status${healthIsError(accountHealth(account)) ? ' is-error' : ''}`}><i />{healthLabels[accountHealth(account)]}</span>
                  <button className="settings-switch" type="button" role="switch" aria-checked={account.sync_enabled !== false} aria-label={`${account.sync_enabled === false ? '启用' : '暂停'}同步 ${account.email}`} disabled={pendingAccounts} onClick={() => void toggleSyncPreference(account)}><span /></button>
                  <div className="settings-row-actions"><button type="button" className="settings-icon-button" title="编辑账户" aria-label={`编辑账户 ${account.email}`} disabled={pendingAccounts} onClick={() => { setAddOpen(false); setEditingAccount(account) }}><Pencil size={14} /></button><button type="button" className="settings-icon-button" title="立即同步" aria-label={`同步 ${account.email}`} disabled={pendingAccounts || account.sync_enabled === false} onClick={() => void syncAccountNow(account)}><RefreshCw size={14} className={syncingAccountIds.has(account.id) ? 'spin' : ''} /></button><button type="button" className="settings-icon-button is-danger" aria-label={`删除账户 ${account.email}`} title="删除账户" disabled={pendingAccounts} onClick={() => void deleteAccount(account)}><Trash2 size={14} /><span className="settings-sr-only">删除</span></button></div>
                </div>)}
                {!accountsQuery.isPending && !accountsQuery.isError && !filtered.length && <div className="settings-empty"><Inbox size={26} /><strong>{accounts.length ? '没有匹配的账户' : '还没有添加账户'}</strong></div>}
              </div>
            </div>
          </>}
          {section === 'groups' && <>
            <div className="settings-section-head"><div><h1>分组管理</h1></div><button data-ui="ST13" className="settings-button is-primary" type="button" onClick={() => groupInputRef.current?.focus()}><Plus size={15} />新建分组</button></div>
            <button className="settings-ungrouped" type="button" onClick={() => showGroupAccounts('ungrouped')}><Folder size={21} /><span><strong>未分组账户</strong></span><b>{accountsQuery.isSuccess ? accounts.filter(a => !a.group_id).length : '—'} 个</b></button>
            <label className="settings-search"><Search size={15} /><input type="search" aria-label="搜索分组" placeholder="搜索分组名称" value={groupSearch} onChange={event => setGroupSearch(event.target.value)} /></label>
            <Status value={feedback.groups} />
            {groupsQuery.isError && <div className="settings-feedback is-error" role="alert">加载分组失败：{errorMessage(groupsQuery.error)} <button className="settings-text-button" type="button" onClick={() => void groupsQuery.refetch()}>重试</button></div>}
            <div className="settings-group-list">
              {groupsQuery.isPending && <div className="settings-empty">正在加载分组…</div>}
              {groups.filter(group => group.name.toLowerCase().includes(groupSearch.trim().toLowerCase())).map(group => <div className="settings-group-row" key={group.id}>
                <span className="settings-group-icon"><Folder size={18} /></span>
                {editingGroup === group.id ? <form className="settings-group-editor" onSubmit={event => {
                  event.preventDefault()
                  if (!rename.trim()) return
                  void run('groups', '重命名分组', async () => {
                    await api.renameGroup(group.id, rename.trim())
                    const view = useMailStore.getState().view
                    if (view.type === 'group' && view.groupId === group.id) useMailStore.setState({ view: { ...view, groupName: rename.trim() } })
                    await refreshOrganization()
                    setEditingGroup(null)
                  }, '分组名称已更新')
                }}><input aria-label="分组名称" value={rename} onChange={event => setRename(event.target.value)} required maxLength={128} autoFocus disabled={pendingGroups} /><button className="settings-button" disabled={pendingGroups} type="submit">保存名称</button><button className="settings-text-button" type="button" disabled={pendingGroups} onClick={() => setEditingGroup(null)}>取消</button></form> : <>
                  <span className="settings-group-copy"><strong>{group.name}（{group.account_count || 0}）</strong></span>
                  <button className="settings-count" type="button" onClick={() => showGroupAccounts(group.id)} aria-label={`查看 ${group.name} 的账户`}>{group.account_count || 0} 个账户</button>
                  <button className="settings-icon-button" type="button" aria-label={`重命名 ${group.name}`} disabled={pendingGroups} onClick={() => { setEditingGroup(group.id); setRename(group.name) }}><Pencil size={15} /></button>
                  <button className="settings-icon-button is-danger" type="button" aria-label={`删除分组 ${group.name}`} disabled={pendingGroups} onClick={() => {
                    if (!confirmAction(`删除分组 ${group.name}？账号和邮件会保留，并从该分组移出。`)) return
                    void run('groups', '删除分组', async () => {
                      await api.deleteGroup(group.id)
                      const state = useMailStore.getState()
                      useMailStore.setState(state.view.type === 'group' && state.view.groupId === group.id
                        ? { view: { type: 'allInbox' }, listFilter: 'all', search: '', selectedKey: null, selectedIds: [] }
                        : { selectedKey: null, selectedIds: [] })
                      if (groupFilter === group.id) setGroupFilter('all')
                      if (bulkGroup === group.id) setBulkGroup('')
                      await resetGroupMailQueries()
                      await refreshOrganization()
                    }, '已删除')
                  }}><Trash2 size={15} /><span className="settings-sr-only">删除</span></button>
                </>}
              </div>)}
              {groupsQuery.isSuccess && !groups.length && <div className="settings-empty">暂无分组</div>}
              {groups.length > 0 && !groups.some(group => group.name.toLowerCase().includes(groupSearch.trim().toLowerCase())) && <div className="settings-empty">没有匹配的分组</div>}
            </div>
            <form className="settings-group-editor settings-card" onSubmit={event => {
              event.preventDefault()
              if (!groupName.trim()) return
              void run('groups', '创建分组', async () => { await api.createGroup({ name: groupName.trim() }); setGroupName(''); await refreshOrganization() }, '分组已创建')
            }}><label className="settings-field"><span>新分组名称</span><input ref={groupInputRef} value={groupName} onChange={event => setGroupName(event.target.value)} placeholder="新分组名" maxLength={128} required disabled={pendingGroups} /></label><button type="submit" className="settings-button is-primary" disabled={pendingGroups}>创建</button></form>
          </>}
          {section === 'general' && <>
            <div className="settings-section-head"><div><h1>通用</h1></div></div>
            <section className="settings-card"><h2>外观</h2>
              <div className="settings-theme-grid" data-ui="ST06">{([
                ['light', '亮色', Sun], ['dark', '深色', Moon], ['system', '跟随系统', Monitor],
              ] as const).map(([value, label, Icon]) => <button key={value} type="button" className={`settings-theme-card${theme === value ? ' is-active' : ''}`} aria-pressed={theme === value} aria-label={label} onClick={() => setTheme(value)}><span className={`settings-theme-preview theme-${value}`} aria-hidden="true"><i /><span><b /><b /><b /></span></span><span className="settings-theme-label"><Icon size={15} />{label}{theme === value && <Check size={15} />}</span></button>)}</div>
              <div className="settings-control-row"><div><strong>账号图标</strong></div><div className="settings-segmented" data-ui="ST07">{([['none', '不展示'], ['brand', '品牌图标'], ['initials', '首字母']] as const).map(([mode, label]) => <button type="button" key={mode} aria-pressed={accountIconMode === mode} onClick={() => setAccountIconMode(mode)}>{label}</button>)}</div></div>
              <div className="settings-control-row"><div><strong>邮件正文深色渲染</strong></div><div className="settings-segmented">{([['smart', '智能深色'], ['original', '保留原色纸张']] as const).map(([mode, label]) => <button type="button" key={mode} aria-pressed={mailBodyDarkMode === mode} onClick={() => setMailBodyDarkMode(mode)}>{label}</button>)}</div></div>
            </section>
            <section className="settings-card">
              <h2>远程图片放行</h2>
              {allowedSendersQuery.isPending ? (
                <div className="settings-empty">正在加载发件人白名单…</div>
              ) : allowedSendersQuery.isError ? (
                <div className="settings-feedback is-error" role="alert">
                  加载失败：{errorMessage(allowedSendersQuery.error)}{' '}
                  <button className="settings-text-button" type="button" onClick={() => void allowedSendersQuery.refetch()}>重试</button>
                </div>
              ) : allowedSenders.length === 0 ? (
                <div className="settings-empty">暂无已放行的发件人</div>
              ) : (
                <div className="settings-sender-allowlist" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {allowedSenders.map((s) => (
                    <div key={s.id} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '8px 12px', border: '1px solid var(--line)', borderRadius: 6, background: 'var(--surface-2)', }} >
                      <div style={{ display: 'flex', flexDirection: 'column' }}>
                        <strong style={{ fontSize: 13 }}>{s.from_address}</strong>
                      </div>
                      <button type="button" className="settings-button is-danger" style={{ fontSize: 12, padding: '4px 8px' }} aria-label={`移除 ${s.from_address} 放行`} disabled={pendingAllowedSenders} onClick={() => void handleRemoveSender(s.id, s.from_address)} >
                        移除
                      </button>
                    </div>
                  ))}
                </div>
              )}
              <Status value={feedback.allowedSenders} />
            </section>
            <section className="settings-card"><h2>元素序号浮层</h2>
              <div className="settings-control-row"><div><strong>启用元素序号浮层</strong></div><button type="button" className={`settings-switch${uiReferenceEnabled ? ' is-active' : ''}`} aria-pressed={uiReferenceEnabled} aria-label="启用元素序号浮层" onClick={() => setUiReferenceEnabled(!uiReferenceEnabled)}><span /></button></div>
              <div className="settings-control-row"><div><strong>唤出快捷键</strong></div><div style={{ display: 'flex', alignItems: 'center', gap: 10 }}><span style={{ fontSize: 12, color: 'var(--muted)' }}>{formatShortcut(uiReferenceShortcut || getDefaultShortcut())}</span>{uiReferenceShortcut && <button type="button" className="settings-button" onClick={() => setUiReferenceShortcut(null)}>恢复默认</button>}</div></div>
            </section>
            <section className="settings-card" data-ui="ST08"><h2>时间与同步</h2>
              {settingsQuery.isError && <div className="settings-feedback is-error" role="alert">加载设置失败：{errorMessage(settingsQuery.error)} <button className="settings-text-button" type="button" onClick={() => void settingsQuery.refetch()}>重试</button></div>}
              <form onSubmit={event => {
                event.preventDefault()
                const patch: Record<string, string> = {}
                if (timezone.trim() !== (saved.app_timezone || '')) patch.app_timezone = timezone.trim()
                if (timeoutSeconds.trim() !== (saved.mail_fetch_timeout_seconds || '')) patch.mail_fetch_timeout_seconds = timeoutSeconds.trim()
                if (!Object.keys(patch).length) { report('general', '没有改动'); return }
                if (patch.app_timezone) { try { new Intl.DateTimeFormat('zh-CN', { timeZone: patch.app_timezone }).format() } catch { report('general', '请输入有效时区，例如 Asia/Shanghai 或 UTC', true); return } }
                const timeoutPatch = patch.mail_fetch_timeout_seconds
                if (timeoutPatch !== undefined && (!Number.isFinite(Number(timeoutPatch)) || Number(timeoutPatch) <= 0)) { report('general', '拉信超时必须为正数', true); return }
                void run('general', '保存设置', async () => { const res = await api.updateSettings(patch); qc.setQueryData(queryKeys.settings, { settings: res.settings, translationApiKeyConfigured: Boolean(res.translation_api_key_configured) }); await qc.invalidateQueries({ queryKey: queryKeys.settings }); setGeneralDraft({}) }, '设置已保存')
              }}><fieldset disabled={pendingGeneral || !settingsQuery.isSuccess}><div className="settings-fields"><label className="settings-field" htmlFor="settings-timezone"><span>时区</span><Combobox id="settings-timezone" value={timezone} onChange={value => setGeneralDraft(current => ({ ...current, app_timezone: value }))} placeholder="Asia/Shanghai" options={['Asia/Shanghai', 'Asia/Tokyo', 'America/New_York', 'Europe/London', 'UTC'].map(value => ({ value, label: '' }))} /></label><label className="settings-field" htmlFor="settings-timeout"><span>拉信超时（秒）</span><input id="settings-timeout" type="number" step="any" value={timeoutSeconds} onChange={event => setGeneralDraft(current => ({ ...current, mail_fetch_timeout_seconds: event.target.value }))} placeholder="30" /></label></div><button className="settings-button is-primary" type="submit">保存</button></fieldset></form><Status value={feedback.general} />
            </section>
            <section className="settings-card" data-ui="ST17"><h2>翻译服务</h2>
              <div className="settings-control-row"><div><strong>测试浏览器翻译</strong></div><button type="button" className="settings-button" data-ui="ST18" disabled={translationChecking} onClick={runTranslationCheck}>{translationChecking ? '测试中…' : '测试浏览器翻译'}</button></div>
              {translationCheck && (
                <div className={`settings-feedback${translationCheck.supported ? '' : ' is-error'}`} role={translationCheck.supported ? 'status' : 'alert'}>
                  {translationCheck.message}
                  {translationCheck.translated && <div style={{ marginTop: 4 }}>样例：{translationCheck.sample} → {translationCheck.translated}</div>}
                </div>
              )}
              {settingsQuery.isError && <div className="settings-feedback is-error" role="alert">加载设置失败：{errorMessage(settingsQuery.error)} <button className="settings-text-button" type="button" onClick={() => void settingsQuery.refetch()}>重试</button></div>}
              <form noValidate onSubmit={event => {
                event.preventDefault()
                const patch: Record<string, string> = {}
                const fields: Array<[keyof typeof translation, string]> = [
                  ['enabled', 'translation_enabled'],
                  ['engine', 'translation_engine'],
                  ['provider', 'translation_provider'],
                  ['allowPrivateHosts', 'translation_allow_private_hosts'],
                  ['endpoint', 'translation_endpoint'],
                  ['model', 'translation_model'],
                  ['maxChars', 'translation_max_chars'],
                  ['timeoutS', 'translation_timeout_s'],
                ]
                for (const [local, key] of fields) {
                  if (!(key in translationDraft)) continue
                  const value = translation[local].trim()
                  if (value !== (saved[key] || '')) patch[key] = value
                }
                const nextApiKey = translationApiKeyDraft.trim()
                if (!Object.keys(patch).length && !nextApiKey) { report('translation', '没有改动'); return }
                if (patch.translation_enabled !== undefined && !['0', '1'].includes(patch.translation_enabled)) { report('translation', '启用状态无效', true); return }
                if (patch.translation_engine !== undefined && !['auto', 'browser', 'server'].includes(patch.translation_engine)) { report('translation', '翻译引擎无效', true); return }
                if (patch.translation_provider !== undefined && !['openai', 'google'].includes(patch.translation_provider)) { report('translation', '翻译服务无效', true); return }
                if (patch.translation_allow_private_hosts !== undefined && !['0', '1'].includes(patch.translation_allow_private_hosts)) { report('translation', '私网放行状态无效', true); return }
                if (patch.translation_max_chars !== undefined && (!Number.isInteger(Number(patch.translation_max_chars)) || Number(patch.translation_max_chars) < 1 || Number(patch.translation_max_chars) > 2000000)) { report('translation', '字符上限必须是 1 到 2000000 的整数', true); return }
                if (patch.translation_timeout_s !== undefined && (!Number.isFinite(Number(patch.translation_timeout_s)) || Number(patch.translation_timeout_s) < 1 || Number(patch.translation_timeout_s) > 600)) { report('translation', '超时必须为 1 到 600 秒', true); return }
                void run('translation', '保存翻译设置', async () => {
                  const res = await api.updateSettings(patch, nextApiKey ? { translationApiKey: nextApiKey } : undefined)
                  qc.setQueryData(queryKeys.settings, { settings: res.settings, translationApiKeyConfigured: Boolean(res.translation_api_key_configured) })
                  await qc.invalidateQueries({ queryKey: queryKeys.settings })
                  setTranslationDraft({})
                  setTranslationApiKeyDraft('')
                }, '翻译设置已保存')
              }}><fieldset disabled={pendingTranslation || !settingsQuery.isSuccess}><div className="settings-fields">
                <div className="settings-field"><span>翻译服务</span><Select value={translation.provider} onChange={value => { setTranslationDraft(current => ({ ...current, translation_provider: value })); if (value === 'google') setTranslationApiKeyDraft('') }} options={[{ value: 'openai', label: 'OpenAI 兼容' }, { value: 'google', label: 'Google 翻译' }]} ariaLabel="翻译服务" /></div>
                <div className="settings-field"><span>翻译引擎</span><Select value={translation.engine} onChange={value => setTranslationDraft(current => ({ ...current, translation_engine: value }))} options={[{ value: 'auto', label: '自动（优先浏览器）' }, { value: 'browser', label: '仅浏览器' }, { value: 'server', label: '仅服务端' }]} ariaLabel="翻译引擎" /></div>
                <div className="settings-field"><span>启用服务端翻译</span><Select value={translation.enabled} onChange={value => setTranslationDraft(current => ({ ...current, translation_enabled: value }))} options={[{ value: '0', label: '关闭' }, { value: '1', label: '启用' }]} ariaLabel="启用服务端翻译" /></div>
                {translation.provider === 'google' ? (
                  <div className="settings-feedback" role="status">Google 翻译无需端点、模型或 API 密钥。</div>
                ) : (<>
                  <div className="settings-field"><span>允许私有/回环端点</span><Select value={translation.allowPrivateHosts} onChange={value => setTranslationDraft(current => ({ ...current, translation_allow_private_hosts: value }))} options={[{ value: '0', label: '关闭' }, { value: '1', label: '允许' }]} ariaLabel="允许私有/回环端点" /></div>
                  <label className="settings-field"><span>服务端点</span><input type="url" value={translation.endpoint} onChange={event => setTranslationDraft(current => ({ ...current, translation_endpoint: event.target.value }))} placeholder="https://api.example.com" /></label>
                  <label className="settings-field"><span>模型</span><input value={translation.model} onChange={event => setTranslationDraft(current => ({ ...current, translation_model: event.target.value }))} placeholder="gpt-4o-mini" /></label>
                  <label className="settings-field"><span>API 密钥{translationApiKeyConfigured ? '（已保存密钥）' : ''}</span><input type="password" autoComplete="new-password" value={translationApiKeyDraft} onChange={event => setTranslationApiKeyDraft(event.target.value)} placeholder={translationApiKeyConfigured ? '留空保持不变' : ''} /></label>
                  <label className="settings-field"><span>单批字符上限</span><input type="number" step="1" min="1" max="2000000" value={translation.maxChars} onChange={event => setTranslationDraft(current => ({ ...current, translation_max_chars: event.target.value }))} /></label>
                  <label className="settings-field"><span>超时（秒）</span><input type="number" step="any" min="1" max="600" value={translation.timeoutS} onChange={event => setTranslationDraft(current => ({ ...current, translation_timeout_s: event.target.value }))} /></label>
                </>)}
              </div><div style={{ display: 'flex', gap: 8, alignItems: 'center' }}><button className="settings-button is-primary" type="submit">保存</button>{translationApiKeyConfigured && <button className="settings-button is-danger" type="button" onClick={() => { if (!confirmAction('确认清除已保存的翻译 API 密钥？')) return; void run('translation', '清除翻译密钥', async () => { const res = await api.updateSettings({}, { clearTranslationApiKey: true }); qc.setQueryData(queryKeys.settings, { settings: res.settings, translationApiKeyConfigured: Boolean(res.translation_api_key_configured) }); await qc.invalidateQueries({ queryKey: queryKeys.settings }); setTranslationApiKeyDraft('') }, '翻译密钥已清除') }}>清除密钥</button>}</div></fieldset></form><Status value={feedback.translation} />
            </section>
            <section className="settings-card"><h2>登录安全</h2>
              <form data-ui="ST09" onSubmit={event => {
                event.preventDefault()
                if (newPassword !== confirmPassword) { report('password', '两次输入的新密码不一致', true); return }
                void run('password', '修改密码', async () => { await api.changePassword(currentPassword, newPassword); setCurrentPassword(''); setNewPassword(''); setConfirmPassword('') }, '密码已更新')
              }}><fieldset disabled={pendingPassword}><div className="settings-fields settings-password-fields"><label className="settings-field" htmlFor="current-password"><span>当前密码</span><input id="current-password" name="current-password" type="password" autoComplete="current-password" value={currentPassword} onChange={event => setCurrentPassword(event.target.value)} required /></label><label className="settings-field" htmlFor="new-password"><span>新密码</span><input id="new-password" name="new-password" type="password" autoComplete="new-password" minLength={8} value={newPassword} onChange={event => setNewPassword(event.target.value)} placeholder="至少 8 位" required /></label><label className="settings-field" htmlFor="confirm-password"><span>确认新密码</span><input id="confirm-password" name="confirm-password" type="password" autoComplete="new-password" minLength={8} value={confirmPassword} onChange={event => setConfirmPassword(event.target.value)} required /></label></div><button className="settings-button is-primary" type="submit">更新密码</button></fieldset></form><Status value={feedback.password} />
              <div className="settings-control-row"><div><strong>退出登录</strong></div><button data-ui="ST16" id="logout-button" type="button" className="settings-button is-danger" disabled={pendingPassword} onClick={() => void run('password', '退出登录', async () => { await api.logout(); qc.clear() })}>退出登录</button></div>
            </section>
          </>}
        </div>
      </div>
      {accountDialogOpen && <AccountDialog key={editingAccount?.id || 'new-account'} account={editingAccount || undefined} groups={groups} groupsAvailable={groupsQuery.isSuccess} onClose={() => { setAddOpen(false); setEditingAccount(null) }} onSaved={async groupId => {
        const wasEditing = editingAccount !== null
        if (editingAccount && (editingAccount.group_id || '') !== groupId) {
          useMailStore.setState({ selectedKey: null, selectedIds: [] })
          await resetGroupMailQueries()
        }
        await refreshOrganization()
        if (!wasEditing) await qc.resetQueries({ queryKey: queryKeys.stats })
        report('accounts', wasEditing ? '账户设置已更新' : '账户已添加')
        setAddOpen(false)
        setEditingAccount(null)
      }} />}
    </section>
  )
}
