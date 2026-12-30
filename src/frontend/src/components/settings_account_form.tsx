import SenderSettings from './sender_settings'
import { useEffect, useRef, useState } from 'react'
import { CircleHelp, X } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { api, type AccountSummary, type ApiError, type OAuthFlowStatusOut, type OAuthMetadataOut } from '../api/client'
import { queryKeys, type GroupItem } from '../api/queries'
import { errorMessage } from '../lib/actions'
import { vendors, inferVendor, defaultProtocol, buildMicrosoftAuthorizeUrl, MICROSOFT_PUBLIC_CLIENT_ID, MICROSOFT_DEFAULT_REDIRECT_URI, type Vendor, type Protocol } from '../lib/account_providers'
import { copyTextToClipboard } from '../lib/clipboard'
import { Select, Combobox } from '../design-system/Select'
import { CollapseDisclosure, RollingNumber, SmoothHeight } from '../design-system/motion'
import CredentialHelp from './credential_help'
export function DeviceCodeCountdown({ expiresAt }: { expiresAt: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  return <RollingNumber value={Math.max(0, Math.ceil(expiresAt - now / 1000))} />
}
type OauthCredentialKey = 'client_id' | 'refresh_token' | 'client_secret'
const OAUTH_CREDENTIAL_KEYS: OauthCredentialKey[] = ['client_id', 'refresh_token', 'client_secret']
function OauthCredentialFields({ provider, oauthMethod, oauth, hasAccount, oauthAuthorized, clientType, onChange }: {
  provider: string
  oauthMethod: 'authorization_code' | 'device_code'
  oauth: Record<OauthCredentialKey, string>
  hasAccount: boolean
  oauthAuthorized: boolean
  clientType: string
  onChange: (key: OauthCredentialKey, value: string) => void
}) {
  return <>{OAUTH_CREDENTIAL_KEYS.filter(key => !(provider === 'graph' && oauthMethod === 'device_code') || key === 'client_id').map(key => <label className="settings-field" key={key} htmlFor={`account-${key.replaceAll('_', '-')}`}><span>{key === 'client_id' ? 'Client ID' : key === 'refresh_token' ? 'Refresh Token' : 'Client Secret'}</span><input id={`account-${key.replaceAll('_', '-')}`} type={key === 'client_id' ? 'text' : 'password'} autoComplete="off" value={oauth[key]} required={!hasAccount && !oauthAuthorized && (key !== 'client_secret' || clientType === 'confidential')} onChange={event => onChange(key, event.target.value)} placeholder={hasAccount ? '留空保持不变' : key === 'client_secret' ? '公共客户端通常不需要；机密客户端填写 secret value' : ''} /></label>)}</>
}
function AccountAliasSection({ aliases, aliasBusy, aliasError, aliasInput, onInputChange, onAdd, onRemove }: {
  aliases: string[]
  aliasBusy: boolean
  aliasError: string
  aliasInput: string
  onInputChange: (value: string) => void
  onAdd: () => void
  onRemove: (alias: string) => void
}) {
  return <div className="settings-field">
    <span>收件别名</span>
    {aliases.length > 0 ? <ul className="settings-alias-list">{aliases.map(alias => <li key={alias}><span>{alias}</span><button type="button" className="settings-button" aria-label={`删除别名 ${alias}`} disabled={aliasBusy} onClick={() => onRemove(alias)}>删除</button></li>)}</ul> : <p className="settings-notice">暂无别名；同步收到投递到其他地址的邮件后会自动发现。</p>}
    <div className="settings-dialog-actions">
      <label className="settings-field" htmlFor="account-alias-input"><span>新增别名</span><input id="account-alias-input" value={aliasInput} onChange={event => onInputChange(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') { event.preventDefault(); onAdd() } }} placeholder="name@example.com" maxLength={320} /></label>
      <button type="button" className="settings-button" disabled={aliasBusy} onClick={onAdd}>新增别名</button>
    </div>
    {aliasError && <p className="settings-feedback is-error" role="alert">{aliasError}</p>}
  </div>
}
export default function AccountDialog({ account, groups, groupsAvailable, onClose, onSaved }: {
  account?: AccountSummary
  groups: GroupItem[]
  groupsAvailable: boolean
  onClose: () => void
  onSaved: (groupId: string) => Promise<void>
}) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const emailRef = useRef<HTMLInputElement>(null)
  const busyRef = useRef(false)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [email, setEmail] = useState(account?.email || '')
  const initialProvider: 'imap' | 'graph' = account?.provider === 'graph' ? 'graph' : 'imap'
  const [provider, setProvider] = useState(initialProvider)
  const [host, setHost] = useState(account?.imap_config?.imap_host || '')
  const [port, setPort] = useState(String(account?.imap_config?.imap_port || (account?.imap_config?.use_ssl === false ? 143 : 993)))
  const [ssl, setSsl] = useState(account?.imap_config?.use_ssl !== false)
  const [password, setPassword] = useState('')
  const initialVendor = account?.provider_profile && account.provider_profile in vendors ? account.provider_profile as Vendor : account?.provider === 'graph' ? 'microsoft' : inferVendor(account?.email || '')
  const [vendor, setVendor] = useState<Vendor>(initialVendor)
  const manualVendor = useRef(!!account)
  const connectionEdited = useRef(false)
  const [username, setUsername] = useState(account?.imap_config?.imap_user || '')
  const [useCustomUsername, setUseCustomUsername] = useState(() => {
    const stored = account?.imap_config?.imap_user
    return !!stored && stored !== account?.email
  })
  const [oauth, setOauth] = useState({ client_id: '', refresh_token: '', client_secret: '', token_uri: '', scope: '' })
  const [clearClientSecret, setClearClientSecret] = useState(false)
  const [requestSend, setRequestSend] = useState(false)
  const [clientType, setClientType] = useState(account?.oauth_client_type || 'public')
  const clientTypeEdited = useRef(!!account?.oauth_client_type)
  const [oauthMethod, setOauthMethod] = useState<'authorization_code' | 'device_code'>('authorization_code')
  const [tenant, setTenant] = useState(account?.oauth_tenant || (account ? '' : 'common'))
  const oauthProvider = 'microsoft'
  const oauthLabel = 'Microsoft'
  const [help, setHelp] = useState(false)
  const [oauthMeta, setOauthMeta] = useState<OAuthMetadataOut | null>(null)
  const [oauthFlow, setOauthFlow] = useState<(OAuthFlowStatusOut & { auth_url?: string }) | null>(null)
  const [popupBlockedUrl, setPopupBlockedUrl] = useState('')
  const [copyTip, setCopyTip] = useState('')
  const flowRef = useRef<string | null>(null)
  const devicePollNotBeforeRef = useRef(0)
  const pollInFlightRef = useRef(false)
  const [msStage, setMsStage] = useState<'start' | 'paste'>('start')
  const [msRedirectUrl, setMsRedirectUrl] = useState('')
  const [msError, setMsError] = useState('')
  const [msRedirectUri, setMsRedirectUri] = useState(MICROSOFT_DEFAULT_REDIRECT_URI)
  const updateOauthFlow = (next: (OAuthFlowStatusOut & { auth_url?: string }) | null) => {
    if (flowRef.current !== next?.flow_id) devicePollNotBeforeRef.current = 0
    flowRef.current = next?.flow_id || null
    setOauthFlow(next)
  }
  const clearActiveFlow = (cancelRemote = true) => {
    const id = flowRef.current
    flowRef.current = null
    devicePollNotBeforeRef.current = 0
    setOauthFlow(null)
    setPopupBlockedUrl('')
    setCopyTip('')
    if (cancelRemote && id && typeof api.cancelOAuthFlow === 'function') { void api.cancelOAuthFlow(id).catch(() => {}) }
  }
  const handleClose = () => {
    clearActiveFlow(true)
    onClose()
  }
  const changeVendor = (next: Vendor, manual = true) => {
    if (manual) manualVendor.current = true
    if (next === vendor) return
    clearActiveFlow(true)
    setMsStage('start'); setMsRedirectUrl(''); setMsError('')
    setVendor(next)
    if (!account) setProvider(defaultProtocol(next))
    setPassword(''); setOauth({ client_id: '', refresh_token: '', client_secret: '', token_uri: '', scope: '' }); setClearClientSecret(false)
    if (!connectionEdited.current) { setHost(vendors[next].host); setPort('993'); setSsl(true) }
  }
  const [groupId, setGroupId] = useState(account?.group_id || '')
  const queryClient = useQueryClient()
  const [aliases, setAliases] = useState<string[]>(() => [...new Set((account?.recipient_addresses || []).map((a) => a.trim().toLowerCase()).filter(Boolean))].sort())
  const [aliasInput, setAliasInput] = useState('')
  const [aliasError, setAliasError] = useState('')
  const [aliasBusy, setAliasBusy] = useState(false)
  const applyAliasUpdate = async (updated: AccountSummary) => {
    setAliases([...new Set((updated.recipient_addresses || []).map((a) => a.trim().toLowerCase()).filter(Boolean))].sort())
    await queryClient.invalidateQueries({ queryKey: queryKeys.accounts })
  }
  const addAlias = async () => {
    if (!account || aliasBusy) return
    const value = aliasInput.trim()
    if (!value) { setAliasError('请输入别名邮箱地址'); return }
    setAliasBusy(true)
    setAliasError('')
    try {
      const updated = await api.addAccountAlias(account.id, value)
      setAliasInput('')
      await applyAliasUpdate(updated)
    } catch (err) {
      setAliasError(errorMessage(err, '新增别名失败'))
    } finally {
      setAliasBusy(false)
    }
  }
  const removeAlias = async (alias: string) => {
    if (!account || aliasBusy) return
    setAliasBusy(true)
    setAliasError('')
    try {
      const updated = await api.deleteAccountAlias(account.id, alias)
      await applyAliasUpdate(updated)
    } catch (err) {
      setAliasError(errorMessage(err, '删除别名失败'))
    } finally {
      setAliasBusy(false)
    }
  }
  useEffect(() => {
    const dialog = dialogRef.current!
    const previousFocus = document.activeElement
    dialog.showModal()
    emailRef.current?.focus()
    return () => {
      dialog.close()
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) previousFocus.focus()
    }
  }, [])
  useEffect(() => {
    let cancelled = false
    if (typeof api.getActiveOAuthFlow === 'function') {
      void api.getActiveOAuthFlow().then(res => {
        if (cancelled || !res?.flow || typeof res.flow.flow_id !== 'string') return
        const flow = res.flow
        const matches = account ? (flow.intent === 'reauthorize' && flow.account_id === account.id) : flow.intent === 'create'
        if (!matches || flow.provider !== 'microsoft') return
        if (!account) {
          manualVendor.current = true
          setVendor('microsoft')
          setProvider('graph')
        }
        clientTypeEdited.current = true
        updateOauthFlow(flow)
        setClientType(flow.client_type)
        setOauthMethod(flow.method || 'authorization_code')
        if (flow.tenant) setTenant(flow.tenant)
        if (flow.group_id) setGroupId(flow.group_id)
        if (flow.client_id) setOauth(old => ({ ...old, client_id: old.client_id || flow.client_id }))
        if (!account && flow.verified_email) setEmail(flow.verified_email)
        if (flow.status === 'failed' && flow.error) setStatus(flow.error)
      }).catch(() => {})
    }
    return () => { cancelled = true }
  }, [account])
  useEffect(() => {
    if (provider === 'imap') return
    let cancelled = false
    if (typeof api.getOAuthMetadata === 'function') {
      void api.getOAuthMetadata(oauthProvider).then(meta => {
        if (cancelled || !meta || typeof meta.callback_path !== 'string') return
        setOauthMeta(meta)
        if (!account && !flowRef.current && !clientTypeEdited.current && (meta.default_client_type === 'public' || meta.default_client_type === 'confidential')) { setClientType(meta.default_client_type) }
      }).catch(() => {})
    }
    return () => { cancelled = true }
  }, [provider, account, oauthProvider])
  const flowId = oauthFlow?.flow_id
  const flowStatus = oauthFlow?.status
  const flowMethod = oauthFlow?.method
  useEffect(() => {
    if (!flowId || flowStatus !== 'pending' || typeof api.getOAuthFlowStatus !== 'function') return
    let stopped = false
    let timer: number | undefined
    const schedule = () => {
      if (stopped) return
      if (timer !== undefined) window.clearTimeout(timer)
      timer = window.setTimeout(() => { void check() }, 1000)
    }
    const check = async () => {
      if (pollInFlightRef.current) { schedule(); return }
      if (flowMethod === 'device_code' && Date.now() < devicePollNotBeforeRef.current) { schedule(); return }
      pollInFlightRef.current = true
      try {
        const next = await (flowMethod === 'device_code' ? api.pollOAuthFlow(flowId) : api.getOAuthFlowStatus(flowId))
        if (stopped) return
        if (flowMethod === 'device_code') devicePollNotBeforeRef.current = 0
        setOauthFlow(prev => prev && prev.flow_id === next.flow_id ? { ...prev, ...next } : prev)
        if (next.status === 'authorized') {
          if (!account && next.verified_email) setEmail(next.verified_email)
          setPopupBlockedUrl('')
          setStatus('')
        } else if ((next.status === 'failed' || next.status === 'expired') && next.error) { setStatus(next.error) }
      } catch (err) {
        if (!stopped && flowMethod === 'device_code' && err && typeof err === 'object') {
          const apiError = err as ApiError
          if (apiError.status === 429) {
            devicePollNotBeforeRef.current = Date.now() + Math.max(1, apiError.retryAfterSeconds ?? 5) * 1000
            return
          }
        }
        if (!stopped) setStatus(errorMessage(err, `获取 ${oauthLabel} 授权状态失败`))
      } finally {
        pollInFlightRef.current = false
        schedule()
      }
    }
    schedule()
    const onFocus = () => { void check() }
    window.addEventListener('focus', onFocus)
    return () => {
      stopped = true
      if (timer !== undefined) window.clearTimeout(timer)
      window.removeEventListener('focus', onFocus)
    }
  }, [flowId, flowStatus, flowMethod, account, oauthLabel])
  const startOAuth = async () => {
    if (busyRef.current) return
    setStatus('')
    setPopupBlockedUrl('')
    const missing: string[] = []
    if (!account && !oauth.client_id.trim()) missing.push('Client ID')
    const device = provider === 'graph' && oauthMethod === 'device_code'
    const requiresSecret = !device && (clientType === 'confidential' || provider === 'graph')
    if (!account && requiresSecret && !oauth.client_secret.trim()) missing.push('Client Secret')
    if (!device && oauthMeta && !oauthMeta.origin_configured) missing.push('可信回调地址 (MAIL_CORE_PUBLIC_ORIGIN)')
    if (missing.length) {
      setStatus(`缺少 OAuth 配置项：${missing.join('、')}。请补齐配置或点击「如何获取凭据」查看步骤。`)
      return
    }
    busyRef.current = true
    setBusy(true)
    try {
      clearActiveFlow(true)
      const started = await api.startOAuthFlow({
        enable_sending: requestSend,
        provider: oauthProvider,
        method: provider === 'graph' ? oauthMethod : 'authorization_code',
        ...(provider === 'graph' ? { tenant } : {}),
        intent: account ? 'reauthorize' : 'create',
        ...(account ? { account_id: account.id } : {}),
        ...(email.trim() ? { email_hint: email.trim() } : {}),
        ...(groupId && groupsAvailable ? { group_id: groupId } : {}),
        client_type: (device ? 'public' : clientType) as 'public' | 'confidential',
        ...(oauth.client_id.trim() ? { client_id: oauth.client_id.trim() } : {}),
        ...(!device && oauth.client_secret.trim() ? { client_secret: oauth.client_secret.trim() } : {}),
      })
      updateOauthFlow({
        flow_id: started.flow_id,
        provider: started.provider,
        intent: started.intent,
        account_id: account?.id || null,
        group_id: groupId || null,
        client_type: started.client_type,
        client_id: oauth.client_id.trim(),
        status: 'pending',
        verified_email: null,
        error: null,
        redirect_uri: started.redirect_uri,
        expires_at: started.expires_at,
        method: started.method, tenant: started.tenant,
        user_code: started.user_code, verification_uri: started.verification_uri,
        auth_url: started.auth_url,
      })
      if (device) return
      const opened = typeof window.open === 'function' ? window.open(started.auth_url, '_blank', 'noopener') : null
      if (opened && typeof opened === 'object') {
        try { opened.opener = null } catch { /* ignore */ }
      } else { setPopupBlockedUrl(started.auth_url) }
    } catch (err) {
      setStatus(errorMessage(err, `发起 ${oauthLabel} 登录授权失败`))
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }
  const msEffectiveClientId = oauth.client_id.trim() || oauthMeta?.microsoft_client_id || MICROSOFT_PUBLIC_CLIENT_ID
  const openMicrosoftAuth = () => {
    const url = buildMicrosoftAuthorizeUrl({ clientId: msEffectiveClientId, redirectUri: msRedirectUri.trim() || MICROSOFT_DEFAULT_REDIRECT_URI, email: email.trim(), })
    const opened = typeof window.open === 'function' ? window.open(url, '_blank', 'noopener') : null
    if (opened && typeof opened === 'object') {
      try { opened.opener = null } catch { /* ignore */ }
    }
    setMsError('')
    setStatus('')
    setMsStage('paste')
  }
  const submitMicrosoftExchange = async () => {
    if (busyRef.current) return
    if (!msRedirectUrl.trim()) {
      setMsError('请粘贴地址栏中的完整重定向链接后再提交。')
      return
    }
    busyRef.current = true
    setBusy(true)
    setMsError('')
    let saved = false
    try {
      await api.exchangeMicrosoftRedirectUrl({
        redirected_url: msRedirectUrl.trim(),
        ...(groupId && groupsAvailable ? { group_id: groupId } : {}),
        client_id: msEffectiveClientId,
        redirect_uri: msRedirectUri.trim() || MICROSOFT_DEFAULT_REDIRECT_URI,
      })
      saved = true
      await onSaved(groupId)
    } catch (err) {
      if (saved) setStatus(`账户已添加，刷新失败：${errorMessage(err)}。请关闭窗口后刷新页面。`)
      else setMsError(errorMessage(err, '换取 Token 失败，请检查粘贴的链接后重试'))
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }
  const oauthAuthorized = provider !== 'imap' && oauthFlow?.status === 'authorized'
  const handleOauthFieldChange = (key: OauthCredentialKey, value: string) => { if (key !== 'refresh_token') clearActiveFlow(true); if (key === 'client_secret' && value) setClearClientSecret(false); setOauth(old => ({ ...old, [key]: value })) }
  const showMicrosoftSimplified = !account && vendor === 'microsoft' && provider === 'graph' && !oauthFlow
  const displayedRedirectUri = oauthFlow?.redirect_uri || oauthMeta?.redirect_uri || oauthMeta?.callback_path || `/api/accounts/oauth/callback/${oauthProvider}`
  const isGoogleImap = vendor === 'google' && provider === 'imap'
  const imapHostField = <label className="settings-field" htmlFor="account-imap-host"><span>IMAP 服务器</span><input id="account-imap-host" name="imap_host" value={host} onChange={event => { connectionEdited.current = true; setHost(event.target.value) }} required placeholder="imap.example.com" /></label>
  const imapPortSslFields = <div className="settings-fields"><label className="settings-field" htmlFor="account-imap-port"><span>端口</span><input id="account-imap-port" name="imap_port" type="number" min={1} max={65535} required value={port} onChange={event => { connectionEdited.current = true; setPort(event.target.value) }} /></label><label className="settings-checkbox"><input id="account-imap-ssl" name="use_ssl" type="checkbox" checked={ssl} onChange={event => { connectionEdited.current = true; setSsl(event.target.checked); if (port === '993' && !event.target.checked) setPort('143'); else if (port === '143' && event.target.checked) setPort('993') }} />SSL / TLS</label></div>
  const imapUsernameField = <><label className="settings-checkbox" htmlFor="account-use-custom-username"><input id="account-use-custom-username" type="checkbox" checked={useCustomUsername} onChange={event => setUseCustomUsername(event.target.checked)} />使用自定义登录名</label>{useCustomUsername && <label className="settings-field" htmlFor="account-username"><span>IMAP 登录名</span><input id="account-username" value={username} onChange={event => setUsername(event.target.value)} placeholder={email || '默认完整邮箱地址'} /></label>}</>
  const imapPasswordField = <label className="settings-field" htmlFor="account-password"><span>{isGoogleImap ? '应用专用密码（16 位）' : vendors[vendor].credential}</span><input id="account-password" name="mailbox-password" type="password" autoComplete="new-password" value={password} required={!account} onChange={event => setPassword(event.target.value)} placeholder={account ? '留空保持已保存密码不变' : isGoogleImap ? '请输入 16 位应用专用密码' : '邮箱服务商提供的密码或授权码'} /></label>
  return <dialog className="settings-dialog" ref={dialogRef} aria-labelledby="account-dialog-title" onCancel={event => {
    event.preventDefault()
    if (!busyRef.current || status) handleClose()
  }}>
    <div className="settings-dialog-head"><div><h2 id="account-dialog-title">{account ? '编辑账户' : '添加账户'}</h2></div><button type="button" className="settings-icon-button" aria-label={`关闭${account ? '编辑' : '添加'}账户`} disabled={busy && !status} onClick={handleClose}><X size={18} /></button></div>
    <form data-ui="ST05" onSubmit={async event => {
      event.preventDefault()
      if (busyRef.current) return
      if (showMicrosoftSimplified) { setStatus('请点击「微软授权登录」完成授权，再粘贴重定向链接添加账户'); return }
      if (provider === 'imap' && !host.trim()) { setStatus('请输入 IMAP 服务器地址'); return }
      if (provider !== 'imap' && !oauthAuthorized && oauth.token_uri !== '') {
        let tokenUri: URL
        try {
          tokenUri = new URL(oauth.token_uri)
        } catch {
          setStatus('令牌端点必须是有效的完整 URL')
          return
        }
        if (tokenUri.protocol !== 'https:') {
          setStatus('令牌端点必须使用 HTTPS')
          return
        }
      }
      let credentials: Record<string, unknown> = {}
      if (provider === 'imap' && password) credentials = { password }
      if (provider !== 'imap' && !oauthAuthorized) credentials = Object.fromEntries(Object.entries(oauth).filter(([, value]) => value !== ''))
      const config = {
        ...(provider === 'imap' ? { imap_host: host.trim(), imap_port: Number(port), use_ssl: ssl, ...(useCustomUsername && username.trim() ? { imap_user: username.trim() } : account?.imap_config?.imap_user ? { imap_user: '' } : {}) } : {}),
        ...(!account || vendor !== initialVendor ? { provider_profile: vendor } : {}),
        ...(provider !== 'imap' && (!account || (clientTypeEdited.current && clientType !== (account.oauth_client_type || 'public'))) ? { oauth_client_type: clientType } : {}),
      }
      const parsedPort = Number(port)
      if (provider === 'imap' && (!Number.isInteger(parsedPort) || parsedPort < 1 || parsedPort > 65535)) { setStatus('端口必须为 1–65535 的整数'); return }
      busyRef.current = true
      setBusy(true)
      setStatus('')
      let saved = false
      try {
        if (account) {
          await api.updateAccount(account.id, {
            ...(Object.keys(config).length ? { config } : {}),
            ...(groupId !== (account.group_id || '') && groupsAvailable ? (groupId ? { group_id: groupId } : { clear_group: true }) : {}),
            ...(oauthAuthorized && oauthFlow ? { oauth_flow_id: oauthFlow.flow_id } : Object.keys(credentials).length ? { credentials } : {}),
            ...(!oauthAuthorized && clearClientSecret ? { clear_credentials: ['client_secret'] } : {}),
          })
        } else {
          await api.addAccount({
            email: (oauthAuthorized && oauthFlow?.verified_email ? oauthFlow.verified_email : email).trim(),
            provider,
            ...(groupId && groupsAvailable ? { group_id: groupId } : {}),
            ...(oauthAuthorized && oauthFlow ? { oauth_flow_id: oauthFlow.flow_id } : { credentials }),
            ...(Object.keys(config).length ? { config } : {}),
          })
        }
        flowRef.current = null
        setOauthFlow(null)
        saved = true
        await onSaved(groupId)
      } catch (error) {
        const action = account ? '更新' : '添加'
        setStatus(saved ? `账户已${action}，刷新失败：${errorMessage(error)}。请关闭窗口后刷新页面。` : errorMessage(error, `账户${action}失败`))
      } finally {
        busyRef.current = false
        setBusy(false)
      }
    }}>
      <fieldset disabled={busy}>
        <label className="settings-field" htmlFor="account-email"><span>邮箱地址</span><input ref={emailRef} id="account-email" name="email" type="email" autoComplete="email" value={email} onChange={event => { setEmail(event.target.value); if (!manualVendor.current) changeVendor(inferVendor(event.target.value), false) }} readOnly={!!account || oauthAuthorized} required={!oauthAuthorized} placeholder="name@example.com" maxLength={320} /></label>
        <label className="settings-field" htmlFor="account-vendor"><span>邮箱供应商</span><Select id="account-vendor" value={vendor} disabled={!!account} onChange={value => changeVendor(value as Vendor)} options={Object.entries(vendors).map(([key, info]) => ({ value: key, label: info.label }))} /></label>
        <div className="settings-fields"><label className="settings-field" htmlFor="account-provider"><span>连接方式</span><Select id="account-provider" value={provider} disabled={!!account} onChange={value => { clearActiveFlow(true); setProvider(value as Protocol); setPassword(''); setOauth({ client_id: '', refresh_token: '', client_secret: '', token_uri: '', scope: '' }); setClearClientSecret(false) }} options={vendor === 'microsoft' ? [{ value: 'graph', label: 'Microsoft OAuth / Graph' }] : vendor === 'google' ? [{ value: 'imap', label: 'IMAP（应用专用密码）' }] : [{ value: 'imap', label: 'IMAP' }]} /></label><label className="settings-field" htmlFor="account-group"><span>所属分组</span><Select id="account-group" value={groupId} onChange={setGroupId} disabled={!groupsAvailable} options={[{ value: '', label: '不加入分组' }, ...groups.map(group => ({ value: group.id, label: group.name }))]} /></label></div>
        <button type="button" className="settings-button" aria-label="如何获取账户凭据" onClick={() => setHelp(true)}><CircleHelp size={16} /> 如何获取凭据</button>
        <CollapseDisclosure open={/@(proton\.me|protonmail\.com|pm\.me|protonmail\.ch)$/i.test(email.trim())}>
          {/@(proton\.me|protonmail\.com|pm\.me|protonmail\.ch)$/i.test(email.trim()) && <p className="settings-notice">Proton 邮箱不支持直连公网 IMAP。</p>}
        </CollapseDisclosure>
        <SmoothHeight>
        {provider === 'imap' ? <>
          {isGoogleImap ? <>
            {imapPasswordField}
            <details className="settings-advanced"><summary>高级网络设置</summary>
              {imapHostField}
              {imapPortSslFields}
              {imapUsernameField}
            </details>
          </> : <>
            {imapHostField}
            {imapPortSslFields}
            {imapUsernameField}
            {imapPasswordField}
          </>}
        </> : showMicrosoftSimplified ? <>
          {msStage === 'start' ? <>
            <details className="settings-advanced"><summary>高级选项</summary>
              <label className="settings-field" htmlFor="account-client-id"><span>自定义 Client ID</span><input id="account-client-id" value={oauth.client_id} onChange={event => setOauth(old => ({ ...old, client_id: event.target.value }))} placeholder={MICROSOFT_PUBLIC_CLIENT_ID} /></label>
              <label className="settings-field" htmlFor="account-ms-redirect-uri"><span>自定义重定向 URI</span><input id="account-ms-redirect-uri" value={msRedirectUri} onChange={event => setMsRedirectUri(event.target.value)} placeholder={MICROSOFT_DEFAULT_REDIRECT_URI} /></label>
            </details>
            <div className="settings-dialog-actions"><button type="button" className="settings-button is-primary" onClick={openMicrosoftAuth}>微软授权登录</button></div>
          </> : <>
            <p className="settings-notice">完成微软授权后，将浏览器跳转后的完整 localhost 网址粘贴到下方：</p>
            <label className="settings-field" htmlFor="account-ms-redirect-url"><span>重定向链接</span><input id="account-ms-redirect-url" value={msRedirectUrl} onChange={event => setMsRedirectUrl(event.target.value)} placeholder="请粘贴地址栏中的完整重定向链接..." /></label>
            {msError && <p className="settings-feedback is-error" role="alert">{msError}</p>}
            <div className="settings-dialog-actions">
              <button type="button" className="settings-button is-primary" onClick={() => void submitMicrosoftExchange()}>换取 Token 并添加</button>
              <button type="button" className="settings-button" onClick={openMicrosoftAuth}>重新打开授权页面</button>
              <button type="button" className="settings-button" onClick={() => { setMsStage('start'); setMsError('') }}>返回上一步</button>
            </div>
          </>}
        </> : <>
          <label className="settings-field" htmlFor="account-client-type"><span>OAuth 应用类型</span><Select id="account-client-type" value={clientType} disabled={provider === 'graph' && oauthMethod === 'device_code'} onChange={value => { clientTypeEdited.current = true; clearActiveFlow(true); setClientType(value) }} options={[{ value: 'public', label: '公共客户端 / 桌面应用' }, { value: 'confidential', label: '机密客户端 / Web 应用' }]} /></label>
          {provider === 'graph' && <>
            <label className="settings-field" htmlFor="account-oauth-method"><span>Microsoft 登录方式</span><Select id="account-oauth-method" value={oauthMethod} onChange={value => { clearActiveFlow(true); setOauthMethod(value as 'authorization_code' | 'device_code'); clientTypeEdited.current = true; if (value === 'device_code') { setClientType('public'); setOauth(old => ({ ...old, client_secret: '' })) } else setClientType(oauthMeta?.default_client_type || 'public') }} options={[{ value: 'authorization_code', label: '浏览器登录' }, { value: 'device_code', label: '设备码登录' }]} /></label>
            <label className="settings-field" htmlFor="account-tenant"><span>Microsoft 账号类型 / 租户</span><Combobox id="account-tenant" placeholder="留空复用已保存租户；新账户默认 common" value={tenant} onChange={value => { clearActiveFlow(true); setTenant(value) }} options={[{ value: 'common', label: '个人和组织账号' }, { value: 'consumers', label: '个人 Outlook / Hotmail' }, { value: 'organizations', label: 'Microsoft 365 组织账号' }]} /></label>
          </>}
          {<>
            {!(provider === 'graph' && oauthMethod === 'device_code') && <>
            <label className="settings-field" htmlFor="account-redirect-uri"><span>OAuth 回调地址（Redirect URI）</span><input id="account-redirect-uri" readOnly value={displayedRedirectUri} /></label></>}
            <div className="settings-dialog-actions">
              {!(provider === 'graph' && oauthMethod === 'device_code') && <button type="button" className="settings-button" onClick={async () => {
                try {
                  await copyTextToClipboard(displayedRedirectUri)
                  setCopyTip('已复制回调地址')
                } catch {
                  setCopyTip('请手动复制上方回调地址')
                }
              }}>复制回调地址</button>}
              <button type="button" className="settings-button is-primary" disabled={clearClientSecret} onClick={() => void startOAuth()}>{account ? '重新授权' : provider === 'graph' && oauthMethod === 'device_code' ? '获取设备验证码' : `使用 ${oauthLabel} 登录`}</button>
              {oauthFlow && <button type="button" className="settings-button" onClick={() => clearActiveFlow(true)}>取消授权</button>}
            </div>
            {oauthFlow?.method === 'device_code' && oauthFlow.status === 'pending' && <div className="settings-notice" role="status">
              <p>验证码：<strong>{oauthFlow.user_code}</strong> · 剩余 <DeviceCodeCountdown expiresAt={oauthFlow.expires_at} /> 秒</p>
              <p>{oauthFlow.verification_uri}</p>
              <button type="button" className="settings-button" onClick={async () => {
                try {
                  await copyTextToClipboard(oauthFlow.user_code || '')
                  setCopyTip('已复制验证码')
                } catch {
                  setCopyTip('复制失败，请手动复制验证码')
                }
              }}>复制验证码</button>
              <a href={oauthFlow.verification_uri || undefined} target="_blank" rel="noopener noreferrer">打开微软登录页</a>
            </div>}
            {copyTip && <p className="settings-notice" role="status">{copyTip}</p>}
            {!(provider === 'graph' && oauthMethod === 'device_code') && oauthMeta && !oauthMeta.origin_configured && oauthMeta.notice && <p className="settings-notice">{oauthMeta.notice}</p>}
            {popupBlockedUrl && <p className="settings-notice" role="status">浏览器拦截了授权窗口，请<a href={popupBlockedUrl} target="_blank" rel="noopener noreferrer">点击此处打开 {oauthLabel} 授权页面</a>。</p>}
            {oauthFlow?.status === 'pending' && <p className="settings-notice" role="status">正在等待 {oauthLabel} 授权完成…在浏览器完成同意后将自动同步状态。</p>}
            {oauthFlow?.status === 'authorized' && <p className="settings-feedback" role="status">已完成 {oauthLabel} 授权：{oauthFlow.verified_email}。请点击下方「{account ? '保存修改' : '添加'}」完成确认保存。</p>}
          </>}
          <OauthCredentialFields provider={provider} oauthMethod={oauthMethod} oauth={oauth} hasAccount={Boolean(account)} oauthAuthorized={oauthAuthorized} clientType={clientType} onChange={handleOauthFieldChange} />
          {account && <label className="settings-checkbox" htmlFor="account-clear-client-secret"><input id="account-clear-client-secret" type="checkbox" checked={clearClientSecret} disabled={!!oauthFlow} onChange={event => setClearClientSecret(event.target.checked)} />清除已保存的 Client Secret</label>}
          {clearClientSecret && clientType === 'confidential' && <p className="settings-notice">机密客户端必须保留 Client Secret；清除前请切换为公共客户端。</p>}
          <details className="settings-advanced"><summary>高级 OAuth 配置</summary>
            <label className="settings-field" htmlFor="account-token-uri"><span>令牌端点</span><input id="account-token-uri" value={oauth.token_uri} onChange={event => setOauth(old => ({ ...old, token_uri: event.target.value }))} placeholder="https://login.microsoftonline.com/common/oauth2/v2.0/token" /></label>
            <label className="settings-field" htmlFor="account-scope"><span>已授权范围</span><input id="account-scope" value={oauth.scope} onChange={event => setOauth(old => ({ ...old, scope: event.target.value }))} /></label>
          </details>
        </>}
        </SmoothHeight>
      </fieldset>
      {account && (account.provider === 'imap' || account.provider === 'graph') && <SenderSettings key={account.id} id={account.id} graph={account.provider === 'graph'} requestSend={requestSend} onRequest={value => { clearActiveFlow(true); setRequestSend(value) }} />}
      {account && <AccountAliasSection aliases={aliases} aliasBusy={aliasBusy} aliasError={aliasError} aliasInput={aliasInput} onInputChange={setAliasInput} onAdd={() => void addAlias()} onRemove={alias => void removeAlias(alias)} />}
      <CollapseDisclosure open={Boolean(status)}>
        {status && <div className="settings-feedback is-error" role="alert">{status}</div>}
      </CollapseDisclosure>
      <div className="settings-dialog-actions"><button type="button" className="settings-button" onClick={handleClose} disabled={busy && !status}>取消</button>{!showMicrosoftSimplified && <button type="submit" className="settings-button is-primary" disabled={busy}>{busy && !status ? '正在保存…' : account ? '保存修改' : '添加'}</button>}</div>
    </form>
    {help && <CredentialHelp vendor={vendor} protocol={provider} onClose={() => setHelp(false)} />}
  </dialog>
}
