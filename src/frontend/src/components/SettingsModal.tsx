import { StorageOverview } from './settings/storage_overview'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { HardDrive, Folder, Inbox, PanelLeft, Settings as SettingsIcon } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useRef, useState, type FormEvent, type Ref } from 'react'
import { api, type AccountSummary, type SyncPlanOut } from '../api/client'
import { fetchAccounts, fetchGroups, queryKeys, resetGroupMailQueries, resetMailListQueries, type GroupItem } from '../api/queries'
import { fetchAllowedSenders, removeAllowedSender } from '../api/mailCore'
import { syncPlanFailureDetail, waitForSyncPlan } from '../api/sync'
import { GlidingPill } from '../design-system/motion'
import { EASE_OUT_QUINT, IS_TEST_ENV } from '../design-system/motionTokens'
import { confirmAction, errorMessage } from '../lib/actions'
import { checkBrowserTranslation, type BrowserTranslationCheck } from '../lib/browserTranslation'
import { newSyncClientRequestId } from '../lib/syncClientId'
import { useIsWide } from '../lib/viewport'
import { maintenanceScope } from '../lib/viewScope'
import { clearLocalAccountFilter, useMailStore } from '../store/mailStore'
import AccountDialog from './settings_account_form'
import { SettingsAccountsSection } from './settings/SettingsAccountsSection'
import { SettingsGeneralSection } from './settings/SettingsGeneralSection'
import { SettingsGroupsSection } from './settings/SettingsGroupsSection'
import { accountDomain, accountHealth, providers, type Feedback, type Scope, type Section } from './settings/settingsUtils'

const BATCH_CONCURRENCY = 4

export default function SettingsPage({
  sidebarToggleRef,
  oauthReturn = false,
  onOAuthReturnConsumed,
}: {
  sidebarToggleRef?: Ref<HTMLButtonElement>
  oauthReturn?: boolean
  onOAuthReturnConsumed?: () => void
} = {}) {
  const theme = useMailStore((s) => s.theme)
  const setTheme = useMailStore((s) => s.setTheme)
  const mailBodyDarkMode = useMailStore((s) => s.mailBodyDarkMode ?? 'smart')
  const setMailBodyDarkMode = useMailStore((s) => s.setMailBodyDarkMode)
  const accountIconMode = useMailStore((s) => s.accountIconMode)
  const setAccountIconMode = useMailStore((s) => s.setAccountIconMode)
  const uiReferenceEnabled = useMailStore((s) => s.uiReferenceEnabled ?? true)
  const setUiReferenceEnabled = useMailStore((s) => s.setUiReferenceEnabled)
  const uiReferenceShortcut = useMailStore((s) => s.uiReferenceShortcut)
  const setUiReferenceShortcut = useMailStore((s) => s.setUiReferenceShortcut)
  const closeSettings = useMailStore((s) => s.closeSettings)
  const sidebarCollapsed = useMailStore((s) => s.sidebarCollapsed)
  const toggleSidebar = useMailStore((s) => s.toggleSidebar)
  const mobileSidebarOpen = useMailStore((s) => s.mobileSidebarOpen)
  const toggleMobileSidebar = useMailStore((s) => s.toggleMobileSidebar)
  const wide = useIsWide()
  const qc = useQueryClient()

  const accountsQuery = useQuery({ queryKey: queryKeys.accounts, queryFn: fetchAccounts })
  const groupsQuery = useQuery({ queryKey: queryKeys.groups, queryFn: fetchGroups })
  const settingsQuery = useQuery({
    queryKey: queryKeys.settings,
    queryFn: async () => {
      const res = await api.getSettings()
      return {
        settings: res.settings,
        translationApiKeyConfigured: Boolean(res.translation_api_key_configured),
      }
    },
  })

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

  const allowedSendersQuery = useQuery({
    queryKey: ['allowed-senders'],
    queryFn: ({ signal }) => fetchAllowedSenders(signal),
    enabled: section === 'general',
  })
  const allowedSenders = allowedSendersQuery.data || []

  const handleRemoveSender = async (senderId: string, email: string) => {
    if (!confirmAction(`移除发件人 ${email} 的自动放行？再次打开相关邮件将恢复拦截。`)) return
    if (pendingRef.current.has('allowedSenders')) return
    setScopePending('allowedSenders', true)
    try {
      await removeAllowedSender(senderId)
      setFeedback((current) => {
        const next = { ...current }
        delete next.allowedSenders
        return next
      })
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
  const domains = [...new Set(accounts.map((account) => accountDomain(account.email)).filter(Boolean))].sort((a, b) =>
    a.localeCompare(b),
  )
  const filtered = accounts.filter(
    (a) =>
      (!query ||
        `${a.email} ${providers[a.provider] || a.provider} ${a.group_name || '未分组'} ${(a.recipient_addresses || []).join(' ')}`
          .toLowerCase()
          .includes(query)) &&
      (groupFilter === 'all' || (groupFilter === 'ungrouped' ? !a.group_id : a.group_id === groupFilter)) &&
      (stateFilter === 'all' ||
        (stateFilter === 'enabled'
          ? a.sync_enabled !== false
          : stateFilter === 'disabled'
            ? a.sync_enabled === false
            : accountHealth(a) === stateFilter)) &&
      (domainFilter === 'all' || accountDomain(a.email) === domainFilter),
  )

  const selectedAccounts = accounts.filter((a) => selected.has(a.id))
  const filteredSelected = filtered.filter((a) => selected.has(a.id)).length
  const allSelected = filtered.length > 0 && filteredSelected === filtered.length
  const accountDialogOpen = addOpen || editingAccount !== null

  useEffect(() => {
    if (selectAllRef.current) selectAllRef.current.indeterminate = filteredSelected > 0 && !allSelected
  }, [filteredSelected, allSelected])

  useEffect(() => {
    const hasOAuthReturn = oauthReturn || (typeof window !== 'undefined' && window.location.hash === '#oauth-return')
    if (!hasOAuthReturn || typeof api.getActiveOAuthFlow !== 'function' || accountsQuery.isPending) return
    const loadedAccounts = accountsQuery.data || []
    let cancelled = false
    void api
      .getActiveOAuthFlow()
      .then((res) => {
        if (cancelled || !res?.flow) return
        setSection('accounts')
        if (res.flow.intent === 'create') {
          setEditingAccount(null)
          setAddOpen(true)
        } else if (res.flow.account_id) {
          const target = loadedAccounts.find((a) => a.id === res.flow?.account_id)
          if (target) {
            setAddOpen(false)
            setEditingAccount(target)
          }
        }
      })
      .catch(() => {})
      .finally(() => {
        if (cancelled) return
        if (typeof window !== 'undefined' && window.location.hash === '#oauth-return') {
          window.history?.replaceState?.(null, '', `${window.location.pathname}${window.location.search}`)
        }
        onOAuthReturnConsumed?.()
      })
    return () => {
      cancelled = true
    }
  }, [accountsQuery.isPending, accountsQuery.data, oauthReturn, onOAuthReturnConsumed])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented && !accountDialogOpen) closeSettings()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [closeSettings, accountDialogOpen])

  function report(scope: Scope, message: string, error = false) {
    setFeedback((current) => ({ ...current, [scope]: { message, error } }))
  }

  function setScopePending(scope: Scope, value: boolean) {
    if (value) pendingRef.current.add(scope)
    else pendingRef.current.delete(scope)
    setPendingScopes((current) => ({ ...current, [scope]: value }))
  }

  async function run<T>(
    scope: Scope,
    label: string,
    fn: () => Promise<T>,
    success: string | ((result: T) => string) = `${label}成功`,
  ) {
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
      qc.invalidateQueries({ queryKey: ['mail-core'], predicate: (query) => query.queryKey[1] !== 'stats' }),
    ])
    if (qc.getQueryData<AccountSummary[]>(queryKeys.accounts)?.length) {
      await qc.invalidateQueries({ queryKey: queryKeys.stats })
    }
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
    const result = await run(
      'accounts',
      labels[action],
      async () => {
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
        setSelected(new Set(failed.map((item) => item.id)))
        await refreshOrganization()
        return { failed, count: targets.length }
      },
      (data) => `${data.count - data.failed.length} 个成功，${data.failed.length} 个失败`,
    )
    if (result.ok && result.data.failed.length) {
      report(
        'accounts',
        `${result.data.count - result.data.failed.length} 个成功，${result.data.failed.length} 个失败\n${result.data.failed
          .map((item) => item.message)
          .join('\n')}`,
        true,
      )
    }
  }

  async function deleteAccount(account: AccountSummary) {
    if (!confirmAction(`删除账户 ${account.email}？此操作会删除本地关联邮件，不会删除邮箱服务商上的邮件。`)) return
    await run(
      'accounts',
      '删除账户',
      async () => {
        await api.deleteAccount(account.id)
        qc.removeQueries({ queryKey: queryKeys.verificationCodes })
        qc.removeQueries({ queryKey: queryKeys.outgoingAccount(account.id) })
        clearLocalAccountFilter(account.id)
        await qc.invalidateQueries({ queryKey: queryKeys.accounts })
        setSelected((current) => new Set([...current].filter((id) => id !== account.id)))
        const state = useMailStore.getState()
        if ('accountId' in state.view && state.view.accountId === account.id) {
          useMailStore.setState({ view: { type: 'allInbox' }, search: '', listFilter: 'all' })
        }
        useMailStore.setState({ selectedKey: null, selectedIds: [] })
        if (accounts.length === 1) {
          qc.setQueryData(queryKeys.stats, {
            total_unread: 0,
            total_count: 0,
            accounts: [],
            folder_stats_by_account: null,
          })
        } else {
          await qc.resetQueries({ queryKey: queryKeys.stats })
        }
        await resetMailListQueries()
        await refreshOrganization()
      },
      '已删除',
    )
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
      await awaitImmediateSync(async () =>
        api.createSyncIntent({
          client_request_id: newSyncClientRequestId(),
          trigger: 'manual',
          scope: maintenanceScope(),
        }),
      )
    } finally {
      setSyncAllRunning(false)
    }
  }

  async function syncAccountNow(account: AccountSummary) {
    setSyncingAccountIds((current) => new Set(current).add(account.id))
    try {
      await awaitImmediateSync(async () =>
        api.createSyncIntent({
          client_request_id: newSyncClientRequestId(),
          trigger: 'manual',
          scope: maintenanceScope(account.id),
        }),
      )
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
            const plan = await api.createSyncIntent({
              client_request_id: newSyncClientRequestId(),
              trigger: 'manual',
              scope: maintenanceScope(account.id),
            })
            submitted.push({ account, plan })
          } catch (error) {
            failed.push({ id: account.id, message: `${account.email}：${errorMessage(error)}` })
          }
        }
      }
      await Promise.all(Array.from({ length: Math.min(BATCH_CONCURRENCY, targets.length) }, () => worker()))
      if (submitted.length) {
        const settled = await Promise.all(
          submitted.map(async (item) => ({ item, result: await waitForSyncPlan(item.plan) })),
        )
        for (const { item, result } of settled) {
          const failure = syncPlanFailureDetail(result.plan)
          if (failure) {
            failed.push({ id: item.account.id, message: `${item.account.email}：${failure}` })
          }
        }
      }
      setSelected(new Set(failed.map((item) => item.id)))
      if (failed.length) {
        report('accounts', failed.map((item) => item.message).join('\n'), true)
      } else {
        await qc.invalidateQueries({ queryKey: queryKeys.accounts })
      }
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
    setTranslationCheck({
      supported: true,
      apiPresent: true,
      availability: 'checking',
      sample: '',
      translated: null,
      message: '正在检查浏览器翻译…',
    })
    void checkBrowserTranslation((progress) => {
      if (translationCheckGenerationRef.current !== generation || translationCheckTerminalRef.current) return
      const percent = Math.round((progress.total ? progress.loaded / progress.total : progress.loaded) * 100)
      setTranslationCheck((current) => (current ? { ...current, message: `正在下载语言包 ${percent}%…` } : current))
    })
      .then((result) => {
        if (translationCheckGenerationRef.current !== generation) return
        translationCheckTerminalRef.current = true
        setTranslationCheck(result)
      })
      .finally(() => {
        if (translationCheckGenerationRef.current === generation) setTranslationChecking(false)
      })
  }

  function handleSubmitGeneral(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const patch: Record<string, string> = {}
    if (timezone.trim() !== (saved.app_timezone || '')) patch.app_timezone = timezone.trim()
    if (timeoutSeconds.trim() !== (saved.mail_fetch_timeout_seconds || '')) {
      patch.mail_fetch_timeout_seconds = timeoutSeconds.trim()
    }
    if (!Object.keys(patch).length) {
      report('general', '没有改动')
      return
    }
    if (patch.app_timezone) {
      try {
        new Intl.DateTimeFormat('zh-CN', { timeZone: patch.app_timezone }).format()
      } catch {
        report('general', '请输入有效时区，例如 Asia/Shanghai 或 UTC', true)
        return
      }
    }
    const timeoutPatch = patch.mail_fetch_timeout_seconds
    if (timeoutPatch !== undefined && (!Number.isFinite(Number(timeoutPatch)) || Number(timeoutPatch) <= 0)) {
      report('general', '拉信超时必须为正数', true)
      return
    }
    void run(
      'general',
      '保存设置',
      async () => {
        const res = await api.updateSettings(patch)
        qc.setQueryData(queryKeys.settings, {
          settings: res.settings,
          translationApiKeyConfigured: Boolean(res.translation_api_key_configured),
        })
        await qc.invalidateQueries({ queryKey: queryKeys.settings })
        setGeneralDraft({})
      },
      '设置已保存',
    )
  }

  function handleSubmitTranslation(event: FormEvent<HTMLFormElement>) {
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
    if (!Object.keys(patch).length && !nextApiKey) {
      report('translation', '没有改动')
      return
    }
    if (patch.translation_enabled !== undefined && !['0', '1'].includes(patch.translation_enabled)) {
      report('translation', '启用状态无效', true)
      return
    }
    if (patch.translation_engine !== undefined && !['auto', 'browser', 'server'].includes(patch.translation_engine)) {
      report('translation', '翻译引擎无效', true)
      return
    }
    if (patch.translation_provider !== undefined && !['openai', 'google'].includes(patch.translation_provider)) {
      report('translation', '翻译服务无效', true)
      return
    }
    if (
      patch.translation_allow_private_hosts !== undefined &&
      !['0', '1'].includes(patch.translation_allow_private_hosts)
    ) {
      report('translation', '私网放行状态无效', true)
      return
    }
    if (
      patch.translation_max_chars !== undefined &&
      (!Number.isInteger(Number(patch.translation_max_chars)) ||
        Number(patch.translation_max_chars) < 1 ||
        Number(patch.translation_max_chars) > 2000000)
    ) {
      report('translation', '字符上限必须是 1 到 2000000 的整数', true)
      return
    }
    if (
      patch.translation_timeout_s !== undefined &&
      (!Number.isFinite(Number(patch.translation_timeout_s)) ||
        Number(patch.translation_timeout_s) < 1 ||
        Number(patch.translation_timeout_s) > 600)
    ) {
      report('translation', '超时必须为 1 到 600 秒', true)
      return
    }
    void run(
      'translation',
      '保存翻译设置',
      async () => {
        const res = await api.updateSettings(patch, nextApiKey ? { translationApiKey: nextApiKey } : undefined)
        qc.setQueryData(queryKeys.settings, {
          settings: res.settings,
          translationApiKeyConfigured: Boolean(res.translation_api_key_configured),
        })
        await qc.invalidateQueries({ queryKey: queryKeys.settings })
        setTranslationDraft({})
        setTranslationApiKeyDraft('')
      },
      '翻译设置已保存',
    )
  }

  function handleClearTranslationApiKey() {
    if (!confirmAction('确认清除已保存的翻译 API 密钥？')) return
    void run(
      'translation',
      '清除翻译密钥',
      async () => {
        const res = await api.updateSettings({}, { clearTranslationApiKey: true })
        qc.setQueryData(queryKeys.settings, {
          settings: res.settings,
          translationApiKeyConfigured: Boolean(res.translation_api_key_configured),
        })
        await qc.invalidateQueries({ queryKey: queryKeys.settings })
        setTranslationApiKeyDraft('')
      },
      '翻译密钥已清除',
    )
  }

  function handleSubmitPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (newPassword !== confirmPassword) {
      report('password', '两次输入的新密码不一致', true)
      return
    }
    void run(
      'password',
      '修改密码',
      async () => {
        await api.changePassword(currentPassword, newPassword)
        setCurrentPassword('')
        setNewPassword('')
        setConfirmPassword('')
      },
      '密码已更新',
    )
  }

  function handleSubmitRenameGroup(event: FormEvent<HTMLFormElement>, group: GroupItem) {
    event.preventDefault()
    if (!rename.trim()) return
    void run(
      'groups',
      '重命名分组',
      async () => {
        await api.renameGroup(group.id, rename.trim())
        const view = useMailStore.getState().view
        if (view.type === 'group' && view.groupId === group.id) {
          useMailStore.setState({ view: { ...view, groupName: rename.trim() } })
        }
        await refreshOrganization()
        setEditingGroup(null)
      },
      '分组名称已更新',
    )
  }

  function handleDeleteGroup(group: GroupItem) {
    if (!confirmAction(`删除分组 ${group.name}？账号和邮件会保留，并从该分组移出。`)) return
    void run(
      'groups',
      '删除分组',
      async () => {
        await api.deleteGroup(group.id)
        const state = useMailStore.getState()
        useMailStore.setState(
          state.view.type === 'group' && state.view.groupId === group.id
            ? { view: { type: 'allInbox' }, listFilter: 'all', search: '', selectedKey: null, selectedIds: [] }
            : { selectedKey: null, selectedIds: [] },
        )
        if (groupFilter === group.id) setGroupFilter('all')
        if (bulkGroup === group.id) setBulkGroup('')
        await resetGroupMailQueries()
        await refreshOrganization()
      },
      '已删除',
    )
  }

  function handleCreateGroup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!groupName.trim()) return
    void run(
      'groups',
      '创建分组',
      async () => {
        await api.createGroup({ name: groupName.trim() })
        setGroupName('')
        await refreshOrganization()
      },
      '分组已创建',
    )
  }

  const sectionContent = (
    <>
      {section === 'accounts' && (
        <SettingsAccountsSection
          accounts={accounts}
          filtered={filtered}
          groups={groups}
          domains={domains}
          accountsPending={accountsQuery.isPending}
          accountsError={accountsQuery.error}
          accountsIsError={accountsQuery.isError}
          groupsError={groupsQuery.error}
          groupsIsError={groupsQuery.isError}
          groupsIsSuccess={groupsQuery.isSuccess}
          onRetryAccounts={() => void accountsQuery.refetch()}
          onRetryGroups={() => void groupsQuery.refetch()}
          pendingAccounts={pendingAccounts}
          syncAllRunning={syncAllRunning}
          bulkSyncRunning={bulkSyncRunning}
          syncingAccountIds={syncingAccountIds}
          search={search}
          onSearchChange={setSearch}
          groupFilter={groupFilter}
          onGroupFilterChange={setGroupFilter}
          stateFilter={stateFilter}
          onStateFilterChange={setStateFilter}
          domainFilter={domainFilter}
          onDomainFilterChange={setDomainFilter}
          selected={selected}
          selectedCount={selectedAccounts.length}
          allSelected={allSelected}
          selectAllRef={selectAllRef}
          onToggleSelectAll={(checked) =>
            setSelected((current) => {
              const next = new Set(current)
              filtered.forEach((account) => (checked ? next.add(account.id) : next.delete(account.id)))
              return next
            })
          }
          onToggleSelectAccount={(accountId, checked) =>
            setSelected((current) => {
              const next = new Set(current)
              if (checked) next.add(accountId)
              else next.delete(accountId)
              return next
            })
          }
          onClearSelection={() => setSelected(new Set())}
          bulkGroup={bulkGroup}
          onBulkGroupChange={setBulkGroup}
          onBatch={(action) => void batch(action)}
          onSyncAllNow={() => void syncAllNow()}
          onSyncSelectedNow={() => void syncSelectedNow()}
          onSyncAccountNow={(account) => void syncAccountNow(account)}
          onOpenAdd={() => {
            setEditingAccount(null)
            setAddOpen(true)
          }}
          onOpenEdit={(account) => {
            setAddOpen(false)
            setEditingAccount(account)
          }}
          onMoveAccountGroup={(account, nextGroupId) => {
            void run(
              'accounts',
              '移动账号',
              async () => {
                await moveAccount(account, nextGroupId)
                await refreshOrganization()
              },
              '账号分组已更新',
            )
          }}
          onToggleSyncPreference={(account) => void toggleSyncPreference(account)}
          onDeleteAccount={(account) => void deleteAccount(account)}
          feedback={feedback.accounts}
        />
      )}
      {section === 'groups' && (
        <SettingsGroupsSection
          groups={groups}
          ungroupedCount={accountsQuery.isSuccess ? accounts.filter((a) => !a.group_id).length : null}
          groupsPending={groupsQuery.isPending}
          groupsIsSuccess={groupsQuery.isSuccess}
          groupsIsError={groupsQuery.isError}
          groupsError={groupsQuery.error}
          onRetryGroups={() => void groupsQuery.refetch()}
          pendingGroups={pendingGroups}
          groupSearch={groupSearch}
          onGroupSearchChange={setGroupSearch}
          groupName={groupName}
          onGroupNameChange={setGroupName}
          groupInputRef={groupInputRef}
          editingGroup={editingGroup}
          rename={rename}
          onRenameChange={setRename}
          onStartEditGroup={(group) => {
            setEditingGroup(group.id)
            setRename(group.name)
          }}
          onCancelEditGroup={() => setEditingGroup(null)}
          onSubmitRenameGroup={handleSubmitRenameGroup}
          onDeleteGroup={handleDeleteGroup}
          onCreateGroup={handleCreateGroup}
          onShowGroupAccounts={showGroupAccounts}
          feedback={feedback.groups}
        />
      )}
      {section === 'storage' && <StorageOverview />}
      {section === 'general' && (
        <SettingsGeneralSection
          theme={theme}
          onThemeChange={setTheme}
          accountIconMode={accountIconMode}
          onAccountIconModeChange={setAccountIconMode}
          mailBodyDarkMode={mailBodyDarkMode}
          onMailBodyDarkModeChange={setMailBodyDarkMode}
          allowedSenders={allowedSenders}
          allowedSendersPending={allowedSendersQuery.isPending}
          allowedSendersIsError={allowedSendersQuery.isError}
          allowedSendersError={allowedSendersQuery.error}
          onRetryAllowedSenders={() => void allowedSendersQuery.refetch()}
          pendingAllowedSenders={pendingAllowedSenders}
          onRemoveSender={(senderId, email) => void handleRemoveSender(senderId, email)}
          uiReferenceEnabled={uiReferenceEnabled}
          onToggleUiReference={() => setUiReferenceEnabled(!uiReferenceEnabled)}
          uiReferenceShortcut={uiReferenceShortcut}
          onResetUiReferenceShortcut={() => setUiReferenceShortcut(null)}
          settingsIsSuccess={settingsQuery.isSuccess}
          settingsIsError={settingsQuery.isError}
          settingsError={settingsQuery.error}
          onRetrySettings={() => void settingsQuery.refetch()}
          pendingGeneral={pendingGeneral}
          timezone={timezone}
          timeoutSeconds={timeoutSeconds}
          onTimezoneChange={(value) => setGeneralDraft((current) => ({ ...current, app_timezone: value }))}
          onTimeoutChange={(value) =>
            setGeneralDraft((current) => ({ ...current, mail_fetch_timeout_seconds: value }))
          }
          onSubmitGeneral={handleSubmitGeneral}
          translation={translation}
          translationApiKeyConfigured={translationApiKeyConfigured}
          translationApiKeyDraft={translationApiKeyDraft}
          onTranslationDraftChange={(key, value) =>
            setTranslationDraft((current) => ({ ...current, [key]: value }))
          }
          onTranslationApiKeyDraftChange={setTranslationApiKeyDraft}
          translationCheck={translationCheck}
          translationChecking={translationChecking}
          onRunTranslationCheck={runTranslationCheck}
          pendingTranslation={pendingTranslation}
          onSubmitTranslation={handleSubmitTranslation}
          onClearTranslationApiKey={handleClearTranslationApiKey}
          pendingPassword={pendingPassword}
          currentPassword={currentPassword}
          newPassword={newPassword}
          confirmPassword={confirmPassword}
          onCurrentPasswordChange={setCurrentPassword}
          onNewPasswordChange={setNewPassword}
          onConfirmPasswordChange={setConfirmPassword}
          onSubmitPassword={handleSubmitPassword}
          onLogout={() =>
            void run('password', '退出登录', async () => {
              await api.logout()
              qc.clear()
            })
          }
          feedback={feedback}
        />
      )}
    </>
  )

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
              title={wide ? (sidebarCollapsed ? '展开侧栏' : '收起侧栏') : mobileSidebarOpen ? '关闭导航' : '打开导航'}
              aria-label={wide ? (sidebarCollapsed ? '展开侧栏' : '收起侧栏') : mobileSidebarOpen ? '关闭导航' : '打开导航'}
              aria-expanded={wide ? !sidebarCollapsed : mobileSidebarOpen}
              onClick={wide ? toggleSidebar : toggleMobileSidebar}
            >
              <PanelLeft size={18} />
            </button>
            <span className="settings-nav-title">设置</span>
          </div>
          <span className="settings-nav-caption">邮箱管理</span>
          <button
            data-ui="ST10"
            type="button"
            className="settings-nav-item"
            aria-current={section === 'accounts' ? 'page' : undefined}
            onClick={() => setSection('accounts')}
          >
            {section === 'accounts' && <GlidingPill layoutId="settings-nav-pill" className="ds-nav-gliding-pill" />}
            <span className="settings-nav-item-content">
              <Inbox size={16} />
              账户管理
            </span>
          </button>
          <button
            data-ui="ST11"
            type="button"
            className="settings-nav-item"
            aria-current={section === 'groups' ? 'page' : undefined}
            onClick={() => setSection('groups')}
          >
            {section === 'groups' && <GlidingPill layoutId="settings-nav-pill" className="ds-nav-gliding-pill" />}
            <span className="settings-nav-item-content">
              <Folder size={16} />
              分组管理
            </span>
          </button>
          <span className="settings-nav-caption">应用</span>
          <button
            data-ui="ST12"
            type="button"
            className="settings-nav-item"
            aria-current={section === 'general' ? 'page' : undefined}
            onClick={() => setSection('general')}
          >
            {section === 'general' && <GlidingPill layoutId="settings-nav-pill" className="ds-nav-gliding-pill" />}
            <span className="settings-nav-item-content">
              <SettingsIcon size={16} />
              通用
            </span>
          </button>
          <button type="button" className="settings-nav-item"
            aria-current={section === 'storage' ? 'page' : undefined} onClick={() => setSection('storage')}>
            {section === 'storage' && <GlidingPill layoutId="settings-nav-pill" className="ds-nav-gliding-pill" />}
            <span className="settings-nav-item-content"><HardDrive size={16} />存储</span>
          </button>
        </nav>
        {IS_TEST_ENV ? (
          <div className={`settings-content settings-content-${section}`}>{sectionContent}</div>
        ) : (
          <motion.div
            key={section}
            className={`settings-content settings-content-${section}`}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.16, ease: EASE_OUT_QUINT }}
          >
            {sectionContent}
          </motion.div>
        )}
      </div>
      {accountDialogOpen && (
        <AccountDialog
          key={editingAccount?.id || 'new-account'}
          account={editingAccount || undefined}
          groups={groups}
          groupsAvailable={groupsQuery.isSuccess}
          onClose={() => {
            setAddOpen(false)
            setEditingAccount(null)
          }}
          onSaved={async (groupId) => {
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
          }}
        />
      )}
    </section>
  )
}
