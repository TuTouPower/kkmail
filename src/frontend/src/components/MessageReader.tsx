import { AttachmentLinks, MessageTools } from './message_tools'
import { maskCodes } from '../lib/mask_codes'
import { CorrespondenceControls, CorrespondenceProvider } from './correspondence'
import { memo, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Mail, MailOpen, Trash2, Flag, ArrowLeft, RefreshCw, Sun, Moon, Languages, ImageOff, Image as ImageIcon, Images } from 'lucide-react'
import { adjacentCachedMailIds, findCachedMail, flagOptimistic, invalidateMailListQueries, invalidateMailStatsQueries, isMailListQueryKey, queryKeys, setReadOptimistic, queryClient, removeCachedMail, type MailDetail, type MailItem } from '../api/queries'
import { api } from '../api/client'
import { allowMessageRemoteImages, allowSenderRemoteImages, fetchMailCoreMessage, mailCoreAttachmentUrl, mailCoreToMailDetail, postMailCoreMessageTrash, postMailCoreSyncMessageBody, } from '../api/mailCore'
import { PopoverSurface } from '../design-system/PopoverSurface'
import { CollapseDisclosure, IconSwap } from '../design-system/motion'
import { usePopover } from '../design-system/usePopover'
import { type TranslationEnginePreference } from '../lib/translationProvider'
import { mailKey } from '../lib/mailKey'
import { useMailStore } from '../store/mailStore'
import { confirmAction, errorMessage } from '../lib/actions'
import { MAIL_IFRAME_SANDBOX, buildMailSrcdoc, isHtmlBody } from '../lib/mailBody'
import { formatReaderDate } from '../lib/listDate'
import { displayEmail, displayName } from '../lib/displayName'
import { formatFileSize } from '../lib/formatSize'
import { resolveTheme } from '../lib/theme'
import { logDiagnostic } from '../lib/diagnostics'
import CopyAddress from './CopyAddress'
import { useReaderTranslation } from './use_reader_translation'
type RecipientAddress = { name: string | null; address: string | null; text?: string | null }
function formatRecipientName(name: string): string { return /[",]/.test(name) ? `"${name.replace(/(["\\])/g, '\\$1')}"` : name }
function RecipientList({ raw, addresses }: { raw?: string; addresses?: RecipientAddress[] }) { if (!addresses?.length) return <>{raw || ''}</>
  return <>
    {addresses.map((recipient, index) => <span key={`${recipient.address || recipient.text || recipient.name || 'recipient'}-${index}`}>
      {index > 0 ? ', ' : ''}
      {recipient.address ? <>
        {recipient.name ? `${formatRecipientName(recipient.name)} <` : ''}
        <CopyAddress address={recipient.address}>{recipient.address}</CopyAddress>
        {recipient.name ? '>' : ''}
      </> : recipient.text || recipient.name || ''}
    </span>)}
  </> }
type SelectedMailSnapshot = { key: string | null
  version: number
  snap: string
  mail: MailItem | undefined }
function updateLinked(id: string, patch: Partial<MailItem>) {
  const mail = useMailStore.getState().linkedMail
  if (mail?.id === id) useMailStore.setState({ linkedMail: { ...mail, ...patch } })
}

function useSelectedMail(selectedKey: string | null): MailItem | undefined { const versionRef = useRef(0)
  const memoRef = useRef<SelectedMailSnapshot | null>(null)
  const subscribe = useCallback((cb: () => void) => queryClient.getQueryCache().subscribe((event) => { if (!isMailListQueryKey(event?.query?.queryKey)) return
    versionRef.current += 1
    cb() }), [])
  const getSnapshot = useCallback((): SelectedMailSnapshot => { const version = versionRef.current
    const memo = memoRef.current
    if (memo && memo.key === selectedKey && memo.version === version) return memo
    const mail = findCachedMail(selectedKey)
    const snap = mail ? JSON.stringify(mail) : ''
    if (memo && memo.key === selectedKey && memo.snap === snap) { memo.version = version
      return memo }
    const next = { key: selectedKey, version, snap, mail }
    memoRef.current = next
    return next }, [selectedKey])
  const snapshot = useSyncExternalStore(subscribe, getSnapshot)
  return snapshot.mail }
function recipientAddressSet(detail: MailDetail | undefined): Set<string> {
  const result = new Set<string>()
  for (const recipient of detail?.toAddresses ?? []) {
    const address = recipient.address?.trim().toLowerCase()
    if (address) result.add(address)
  }
  const rawTo = typeof detail?.to === 'string' ? detail.to : ''
  for (const match of rawTo.matchAll(/[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/g)) {
    result.add(match[0].toLowerCase())
  }
  return result
}

const MessageReader = memo(function MessageReader() { const themePref = useMailStore((s) => s.theme)
  const resolvedTheme = resolveTheme(themePref)
  const mailBodyDarkModePref = useMailStore((s) => s.mailBodyDarkMode ?? 'smart')
  const selectedKey = useMailStore((s) => s.selectedKey)
  const setSelectedKey = useMailStore((s) => s.setSelectedKey)
  const [extras, setExtras] = useState<HTMLDivElement | null>(null)
  const [toolbar, setToolbar] = useState<HTMLDivElement | null>(null)
  const [compact, setCompact] = useState(false)
  useEffect(()=>{
    if (!toolbar || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(([entry])=>setCompact(entry.contentRect.width < 500))
    observer.observe(toolbar)
    return ()=>observer.disconnect()
  },[toolbar])
  const [actionStatus, setActionStatus] = useState('')
  const [allowingImages, setAllowingImages] = useState(false)
  const [allowImagesError, setAllowImagesError] = useState('')
  const [prevSelectedKey, setPrevSelectedKey] = useState(selectedKey)
  if (selectedKey !== prevSelectedKey) { setPrevSelectedKey(selectedKey)
    setActionStatus('')
    setAllowingImages(false)
    setAllowImagesError('') }
  const allowImagesAbortRef = useRef<AbortController | null>(null)
  const allowImagesPendingRef = useRef(false)
  const viewModeOverrides = useMailStore((s) => s.viewModeOverrides)
  const setStoreViewModeOverride = useMailStore((s) => s.setViewModeOverride)
  useEffect(() => { allowImagesAbortRef.current?.abort()
    allowImagesAbortRef.current = null
    allowImagesPendingRef.current = false }, [selectedKey])
  const hideCodes = useMailStore(s => s.hideCodes)
  const linked = useMailStore(s => s.linkedMail)
  const selected = useSelectedMail(selectedKey) ?? (linked?.id === selectedKey ? linked : undefined)
  const detailQuery = useQuery({ queryKey: selected
      ? ['detail', 'mail-core', selected.id]
      : ['detail', 'none'], queryFn: async ({ signal }) => { const d = await fetchMailCoreMessage(selected!.id, signal)
      return mailCoreToMailDetail(d) }, retry: false, enabled: !!selected?.id, placeholderData: undefined, })
  const settingsQuery = useQuery({ queryKey: queryKeys.settings, queryFn: async () => { const res = await api.getSettings(); return { settings: res.settings, translationApiKeyConfigured: Boolean(res.translation_api_key_configured) } }, staleTime: 60_000, retry: false })
  const settingsReady = settingsQuery.isSuccess
  const rawTranslationEngine = settingsReady ? settingsQuery.data?.settings?.translation_engine : undefined
  const translationEngine: TranslationEnginePreference | null = settingsReady ? (rawTranslationEngine === 'browser' || rawTranslationEngine === 'server' ? rawTranslationEngine : 'auto') : null
  useEffect(() => { if (!detailQuery.error || !selected?.id) return
    logDiagnostic('error', 'api', '邮件详情加载失败', { message_id: selected.id, error: errorMessage(detailQuery.error, '未知详情错误'), }) }, [detailQuery.error, selected?.id])
  useEffect(() => { if (!detailQuery.isSuccess || !selectedKey) return
    const neighbors = adjacentCachedMailIds(selectedKey)
    if (import.meta.env.MODE === 'test') return
    for (const neighborId of neighbors) { void queryClient.prefetchQuery({ queryKey: ['detail', 'mail-core', neighborId], queryFn: async ({ signal }) => mailCoreToMailDetail(await fetchMailCoreMessage(neighborId, signal)), }) } }, [detailQuery.isSuccess, selectedKey])
  const detail = detailQuery.data
  const senderDisplay = detail?.from || selected?.from || ''
  const senderAddress = detail?.fromAddress || displayEmail(senderDisplay)
  const hasCc = Boolean(detail?.cc || detail?.ccAddresses?.length)
  const body = detail?.body || ''
  const html = Boolean(detail?.body && isHtmlBody(detail.body_type))
  const { open: imageMenuOpen, anchorRef: imageMenuTriggerRef, popoverRef: imageMenuRef, placement: imageMenuPlacement, transformOrigin: imageMenuOrigin, portalTarget: imageMenuPortalTarget, toggle: toggleImageMenu, hide: closeImageMenu } = usePopover<HTMLButtonElement>({ initialFocus: 'first-menuitem' })
  const { currentTranslation, translationStatus, showingTranslation, displayBody, preparedMailHtml, hasRemoteImageContent, showOriginal, setShowOriginal, handleTranslate } = useReaderTranslation({ selectedId: selected?.id ?? null, selectedKey, detail, body, html, settingsQuery, translationEngine })
  const currentMailKey = selected ? mailKey(selected) : undefined
  const loadRemoteImages = Boolean(detail?.remote_images_allowed)
  const remoteMessageAllowed = Boolean(detail?.remote_images_message_allowed)
  const remoteSenderAllowed = Boolean(detail?.remote_images_sender_allowed)
  const canAllowSender = Boolean(detail?.can_allow_sender)
  const remoteImageState = remoteSenderAllowed ? 'sender' : remoteMessageAllowed ? 'message' : 'blocked'
  const remoteImageLabel = remoteImageState === 'sender' ? '已允许此发件人的图片' : remoteImageState === 'message' ? '已允许本封图片' : '远程图片已拦截'
  const finishAllowImages = (controller: AbortController, targetKey: string) => { if (allowImagesAbortRef.current !== controller) return
    allowImagesAbortRef.current = null
    allowImagesPendingRef.current = false
    if (useMailStore.getState().selectedKey === targetKey) setAllowingImages(false) }
  const runAllowImages = async (targetKey: string, request: (signal: AbortSignal) => Promise<boolean>, onSuccess: () => Promise<void>, fallbackError: string) => { if (allowImagesPendingRef.current) return
    allowImagesAbortRef.current?.abort()
    const controller = new AbortController()
    allowImagesAbortRef.current = controller
    allowImagesPendingRef.current = true
    setAllowingImages(true)
    setAllowImagesError('')
    try { await request(controller.signal)
      if (controller.signal.aborted) return
      if (useMailStore.getState().selectedKey === targetKey) await onSuccess()
      else void onSuccess() } catch (err: any) { if (err?.name === 'AbortError' || controller.signal.aborted) return
      if (useMailStore.getState().selectedKey !== targetKey) return
      setAllowImagesError(errorMessage(err, fallbackError)) } finally { finishAllowImages(controller, targetKey) } }
  const handleAllowMessageImages = () => { if (!selected?.id || !selectedKey) return
    const targetId = selected.id
    const targetKey = selectedKey
    void runAllowImages(targetKey, signal => allowMessageRemoteImages(targetId, signal), async () => {
      queryClient.setQueryData<MailDetail>(['detail', 'mail-core', targetId], old => (old ? { ...old, remote_images_allowed: true, remote_images_message_allowed: true } : old))
      await queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', targetId] })
    }, '允许加载图片失败，请重试') }
  const handleAllowSenderImages = () => { if (!selected?.id || !selectedKey) return
    const targetId = selected.id
    const targetKey = selectedKey
    void runAllowImages(targetKey, signal => allowSenderRemoteImages(targetId, signal), async () => {
      await queryClient.invalidateQueries({ queryKey: ['detail'] })
    }, '发件人白名单添加失败，请重试') }
  const isPendingArchive = Boolean(detail && !detail.parse_error && !detail.body && detail.is_archived === false,)
  const archiveState = detail?.archive_state
  const archiveHasError = Boolean(detail?.archive_has_error || archiveState === 'archive_failed')
  const archivePaused = archiveState === 'archive_paused_quota'
  const archiveProcessing = archiveState === 'archive_in_progress'
  interface BodySyncState { messageId: string
    generation: number
    syncing: boolean
    queued: boolean
    error: string | null }
  const [bodySync, setBodySync] = useState<BodySyncState | null>(null)
  const bodySyncGenerationRef = useRef(0)
  const bodySyncAbortRef = useRef<AbortController | null>(null)
  const selectedIdRef = useRef<string | null>(null)
  const autoSyncedMsgIdRef = useRef<string | null>(null)
  useEffect(() => { selectedIdRef.current = selected?.id ?? null }, [selected?.id])
  const currentBodySync = bodySync && selected?.id && bodySync.messageId === selected.id ? bodySync : null
  const syncingBody = currentBodySync?.syncing ?? false
  const syncQueued = currentBodySync?.queued ?? false
  const syncError = currentBodySync?.error ?? null
  const bodySyncView = { pending: isPendingArchive, processing: archiveProcessing, paused: archivePaused, failed: archiveHasError, queued: syncQueued || archiveState === 'archive_pending', syncing: syncingBody, error: syncError, }
  const sourceSyncing = syncingBody || syncQueued || archiveProcessing || isPendingArchive
  const canAutoSyncBody = Boolean(bodySyncView.pending && !detailQuery.isLoading && !bodySyncView.syncing && !syncQueued && !bodySyncView.error && !bodySyncView.failed && !bodySyncView.paused && selected?.id)
  const handleSyncBody = useCallback(async () => { if (!selected?.id || syncingBody) return
    const targetMsgId = selected.id
    const generation = ++bodySyncGenerationRef.current
    bodySyncAbortRef.current?.abort()
    const controller = new AbortController()
    bodySyncAbortRef.current = controller
    const isCurrent = () => selectedIdRef.current === targetMsgId && bodySyncGenerationRef.current === generation
    setBodySync({ messageId: targetMsgId, generation, syncing: true, queued: false, error: null })
    try { const res = await postMailCoreSyncMessageBody(targetMsgId, controller.signal)
      if (!isCurrent()) return
      setBodySync({ messageId: targetMsgId, generation, syncing: false, queued: res.status !== 'complete', error: null, })
      void queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', targetMsgId] }) } catch (err) { if (controller.signal.aborted || !isCurrent()) return
      setBodySync({ messageId: targetMsgId, generation, syncing: false, queued: false, error: errorMessage(err, '同步邮件正文失败'), }) } }, [selected, syncingBody])
  // oxlint-disable react/set-state-in-effect -- clear request state from the previously selected message.
  useEffect(() => { bodySyncGenerationRef.current += 1
    bodySyncAbortRef.current?.abort()
    bodySyncAbortRef.current = null
    setBodySync(null)
    autoSyncedMsgIdRef.current = null
    closeImageMenu(false) }, [selectedKey, closeImageMenu])
  // oxlint-enable react/set-state-in-effect
  useEffect(() => { if (canAutoSyncBody && selected?.id) {
      if (autoSyncedMsgIdRef.current !== selected.id) { autoSyncedMsgIdRef.current = selected.id
        void handleSyncBody() } } }, [canAutoSyncBody, handleSyncBody, selected?.id])
  const mailThemeClass = html ? preparedMailHtml?.classification ?? 'plain' : 'plain'
  const currentOverride = currentMailKey ? viewModeOverrides[currentMailKey] : undefined
  const effectiveBodyDarkMode = currentOverride ?? mailBodyDarkModePref
  const isLightMail = mailThemeClass === 'light'
  const isDarkInverted = resolvedTheme === 'dark' && isLightMail && effectiveBodyDarkMode === 'smart'
  const showDarkToggle = resolvedTheme === 'dark' && Boolean(html) && isLightMail
  const mailSrcdoc = useMemo(() => (displayBody && preparedMailHtml
      ? buildMailSrcdoc(displayBody, { loadRemoteImages, theme: resolvedTheme, classification: preparedMailHtml.classification, preparedHtml: preparedMailHtml, darkModeInvert: isDarkInverted, })
      : ''), [displayBody, loadRemoteImages, preparedMailHtml, resolvedTheme, isDarkInverted],)
  if (!selected) { return (<section className="reader-pane" aria-label="邮件正文">
        <div className="reader-toolbar"><div className="reader-location">未选择邮件</div></div>
        <div className="reader-scroll">
          <div data-ui="MR10" className="no-message">
            <strong>未选择邮件</strong>
          </div>
        </div>
      </section>) }
  async function toggleReadCurrent() { if (!selected) return
    try { await setReadOptimistic([selected], !selected.is_read)
      updateLinked(selected.id, { is_read: !selected.is_read })
      setActionStatus('') } catch (err) { setActionStatus(errorMessage(err, '标记失败')) } }
  async function trashCurrent() { if (!selected) return
    if (!confirmAction(`将「${maskCodes(selected.subject, detail?.codes ?? selected.codes, hideCodes)}」移到废纸篓？`)) return
    const current = () => useMailStore.getState().selectedKey === selected.id
    try {
      const result = await postMailCoreMessageTrash(selected.id)
      if (result.success === false) throw new Error('删除失败')
      removeCachedMail([mailKey(selected)])
      if (current()) setSelectedKey(null)
      await Promise.all([invalidateMailListQueries(), invalidateMailStatsQueries()])
    } catch (err) {
      if (current()) setActionStatus(errorMessage(err, '删除失败'))
    }
  }
  async function toggleFlagged() { if (!selected) return
    try { await flagOptimistic(selected, !selected.is_flagged)
      updateLinked(selected.id, { is_flagged: !selected.is_flagged })
      setActionStatus('') } catch (err) { setActionStatus(errorMessage(err, '标记失败')) } }
  const actions = <>
          {detail && body && (<button
              data-ui="MR14"
              className="reader-action"
              title={!settingsReady
                ? settingsQuery.isError ? '翻译设置加载失败，点击重试' : '翻译设置加载中'
                : translationStatus === 'loading'
                  ? currentTranslation?.progress != null
                    ? `正在下载语言包 ${Math.round(currentTranslation.progress * 100)}%`
                    : '翻译中…'
                  : translationStatus === 'done'
                    ? showOriginal ? '看译文' : '看原文'
                    : currentTranslation?.status === 'error' && !currentTranslation.notConfigured
                      ? '重试翻译'
                      : '翻译'}
              aria-label="翻译邮件正文"
              disabled={translationStatus === 'loading' || settingsQuery.isPending}
              aria-pressed={translationStatus === 'done' ? !showOriginal : undefined}
              onClick={translationStatus === 'done'
                ? () => setShowOriginal((value) => !value)
                : handleTranslate}
            ><Languages size={18} /></button>)}
          {showDarkToggle && (<button
              data-ui="MR11"
              className="reader-action"
              title={isDarkInverted ? '查看原样视图' : '切换至深色视图'}
              aria-label="切换原样/深色视图"
              onClick={() => { if (!currentMailKey) return
                const nextMode = isDarkInverted ? 'original' : 'smart'
                setStoreViewModeOverride(currentMailKey, nextMode) }}
            >
              <IconSwap stateKey={isDarkInverted ? 'sun' : 'moon'}>
                {isDarkInverted ? <Sun size={18} /> : <Moon size={18} />}
              </IconSwap>
            </button>)}
          <button data-ui="MR02" className="reader-action" title={selected.is_read ? '标为未读' : '标为已读'} aria-label={selected.is_read ? '标为未读' : '标为已读'} onClick={toggleReadCurrent} >
            <IconSwap stateKey={selected.is_read ? 'read' : 'unread'}>
              {selected.is_read ? <Mail size={18} /> : <MailOpen size={18} />}
            </IconSwap>
          </button>
          <button data-ui="MR04" className="reader-action" title="移到废纸篓（删除）" aria-label="移到废纸篓（删除）" onClick={trashCurrent}><Trash2 size={18} /></button>
          <button data-ui="MR03" className="reader-action" title={selected.is_flagged ? '取消标记' : '标记邮件'} aria-label={selected.is_flagged ? '取消标记' : '标记邮件'} aria-pressed={selected.is_flagged ?? 'mixed'} onClick={toggleFlagged} >
            <IconSwap stateKey={selected.is_flagged ? 'flagged' : 'unflagged'}>
              <Flag size={18} />
            </IconSwap>
          </button>
  </>
  const handleImageMenuKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(imageMenuRef.current?.querySelectorAll<HTMLButtonElement>('button[role="menuitem"]:not(:disabled)') ?? [])
    if (items.length === 0) return
    const currentIndex = items.indexOf(document.activeElement as HTMLButtonElement)
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const delta = event.key === 'ArrowDown' ? 1 : -1
      items[(currentIndex + delta + items.length) % items.length]?.focus()
    } else if (event.key === 'Home') {
      event.preventDefault()
      items[0]?.focus()
    } else if (event.key === 'End') {
      event.preventDefault()
      items[items.length - 1]?.focus()
    }
  }
  const hasRemoteImageButton = Boolean(detail && !isPendingArchive && html && hasRemoteImageContent)
  const showSenderMenuItem = canAllowSender && !remoteSenderAllowed
  const imageAction = hasRemoteImageButton ? <>
    <button
      data-ui="MR16"
      data-image-state={remoteImageState}
      className="reader-action"
      ref={imageMenuTriggerRef}
      type="button"
      title={remoteImageLabel}
      aria-label={remoteImageLabel}
      aria-haspopup="menu"
      aria-expanded={imageMenuOpen}
      aria-busy={allowingImages || undefined}
      onClick={toggleImageMenu}
    >
      {remoteImageState === 'sender' ? <Images size={17} aria-hidden="true" />
        : remoteImageState === 'message' ? <ImageIcon size={17} aria-hidden="true" />
          : <ImageOff size={17} aria-hidden="true" />}
    </button>
    <PopoverSurface
      controller={{ open: imageMenuOpen, popoverRef: imageMenuRef, placement: imageMenuPlacement, transformOrigin: imageMenuOrigin, portalTarget: imageMenuPortalTarget }}
      className="remote-image-menu"
      role="menu"
      aria-label="远程图片选项"
      onKeyDown={handleImageMenuKeyDown}
    >
      {!loadRemoteImages && <button
        type="button"
        role="menuitem"
        disabled={allowingImages}
        onClick={() => { closeImageMenu(); void handleAllowMessageImages() }}
      >仅加载本封图片</button>}
      {showSenderMenuItem && <button
        type="button"
        role="menuitem"
        disabled={allowingImages}
        onClick={() => { closeImageMenu(); void handleAllowSenderImages() }}
      >始终允许此发件人</button>}
      {loadRemoteImages && !showSenderMenuItem && <div role="menuitem" aria-disabled="true" tabIndex={-1} className="remote-image-menu-status">
        {remoteSenderAllowed ? '已允许此发件人的图片' : '已允许本封图片'}
      </div>}
    </PopoverSurface>
  </> : null
  const compactImageAction = hasRemoteImageButton ? <>
    {!loadRemoteImages && <button
      className="reader-action"
      type="button"
      title="仅加载本封图片"
      aria-label="仅加载本封图片"
      disabled={allowingImages}
      onClick={() => void handleAllowMessageImages()}
    ><ImageOff size={17} aria-hidden="true" /></button>}
    {showSenderMenuItem && <button
      className="reader-action"
      type="button"
      title="始终允许此发件人"
      aria-label="始终允许此发件人"
      disabled={allowingImages}
      onClick={() => void handleAllowSenderImages()}
    ><Images size={17} aria-hidden="true" /></button>}
    {loadRemoteImages && !showSenderMenuItem && <div role="note" className="remote-image-menu-status" onClick={event => event.stopPropagation()}>
      {remoteSenderAllowed ? '已允许此发件人的图片' : '已允许本封图片'}
    </div>}
  </> : null
  const alias = detail?.recipientAlias
  const accountEmail = selected.accountEmail?.trim() || ''
  const showAccount = Boolean(accountEmail && !recipientAddressSet(detail).has(accountEmail.toLowerCase()))
  const showAlias = alias && selected.accountEmail && alias.toLowerCase() !== selected.accountEmail.toLowerCase()
  const toolbarActions = compact ? <>
    {detail && !isPendingArchive && <CorrespondenceControls compact />}
    {compactImageAction}
    {actions}
  </> : actions
  return (<section className="reader-pane" aria-label="邮件正文">
      <div className="reader-scroll">
        <div data-ui="MR08" className="message-paper">
          <div data-ui="MR01" ref={setToolbar} className="reader-toolbar app-toolbar">
            <button className="reader-action mobile-only" title="返回列表" aria-label="返回列表" onClick={() => setSelectedKey(null)}><ArrowLeft size={18} /></button>
          <div data-ui="MR05" className="detail-subject app-toolbar-primary">{maskCodes(detail?.subject || selected.subject, detail?.codes ?? selected.codes, hideCodes)}</div>
            <CorrespondenceProvider key={selected.id} id={selected.id} target={extras} active={Boolean(detail && !isPendingArchive)}>
              <div className="reader-toolbar-actions app-toolbar-actions">
                {!compact && detail && !isPendingArchive && <CorrespondenceControls/>}
                {!compact && imageAction}
                <MessageTools key={'source-'+selected.id} id={selected.id} syncing={sourceSyncing} target={extras}
                  compact={compact}>{toolbarActions}</MessageTools>
              </div>
            </CorrespondenceProvider>
          </div>
          {allowImagesError && <div className="remote-image-error reader-image-error" role="alert">{allowImagesError}</div>}
          <div className="detail-sender-line" style={{ fontSize: 12, marginBottom: 8, display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 4 }}>
            <strong data-ui="MR06">{displayName(senderDisplay)}</strong>
            <span style={{ color: 'var(--muted)' }}> · {formatReaderDate(detail ? detail.date : selected.date)}</span>
            {detail && body && showingTranslation && (<span data-ui="MR15" className="reader-translation-lang">
                译文 · {currentTranslation!.targetLang === 'zh-CN' ? '简体中文' : currentTranslation!.targetLang}
              </span>)}
          </div>
          <CollapseDisclosure open={currentTranslation?.status === 'error'}>
            {currentTranslation?.status === 'error' && (<div role="status" className="reader-translation-error">{currentTranslation.error}</div>)}
          </CollapseDisclosure>
          <div className="reader-address-row" style={{ color: 'var(--muted)', fontSize: 11, marginBottom: hasCc ? 4 : 16 }}>
            {senderAddress ? <div className="reader-address-line reader-sender-address">
              <span className="reader-address-item">发件人：<CopyAddress address={senderAddress}>{senderAddress}</CopyAddress></span>
            </div> : null}
            {detail && (<div data-ui="MR07" className="reader-address-line">
                <span className="reader-address-item">收件人：<RecipientList raw={detail.to} addresses={detail.toAddresses} /></span>
                {showAccount && <span className="reader-address-item reader-recipient-account">收件账号：<CopyAddress address={accountEmail}>{accountEmail}</CopyAddress></span>}
              </div>)}
          </div>
          {hasCc && detail && (
            <div className="reader-address-line" style={{ color: 'var(--muted)', fontSize: 11, marginBottom: 16 }}>
              <span className="reader-address-item">抄送：<RecipientList raw={detail.cc} addresses={detail.ccAddresses} /></span>
            </div>)}
          {showAlias && <div className="reader-address-line reader-alias-line" style={{ color: 'var(--muted)', fontSize: 11, marginBottom: 16 }}>
            <span className="reader-address-item">收件别名：<CopyAddress address={alias}>{alias}</CopyAddress></span>
          </div>}
          <div ref={setExtras}/>

          {actionStatus && <div role="status" style={{ color: 'var(--red)', fontSize: 12, marginBottom: 8 }}>{actionStatus}</div>}
          {detailQuery.isLoading ? (<div style={{ color: 'var(--muted)' }}>正在加载正文…</div>) : detailQuery.error ? (<div role="alert" style={{ color: 'var(--red)' }}>邮件正文加载失败，请稍后重试。</div>) : (<>
              {detail?.parse_error && (<div
                  data-ui="MR-PARSE-ERROR"
                  role="alert"
                  className="parse-error-placeholder"
                  style={{ padding: '16px', textAlign: 'center', color: 'var(--red)', background: 'var(--surface-2)', borderRadius: 8, fontSize: 13, marginBottom: body ? 16 : 0,
                    border: '1px solid var(--line)', }}
                >
                  <p style={{ margin: '0 0 8px 0', fontWeight: 600 }}>邮件解析失败</p>
                  <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)', overflowWrap: 'anywhere' }}>{detail.parse_error}</p>
                </div>)}
              {!body && !detail?.parse_error && detail?.is_archived === false ? (<div className="empty-body-placeholder" style={{ padding: '32px 16px', textAlign: 'center', color: 'var(--muted)', background: 'var(--surface-2)', borderRadius: 8, fontSize: 13, }} >
              {bodySyncView.syncing ? (<div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
                  <RefreshCw size={18} className="spin" style={{ color: 'var(--primary)' }} />
                  <p style={{ margin: 0, fontWeight: 600, color: 'var(--text)' }}>正在提交正文同步任务…</p>
                </div>) : bodySyncView.error ? (<div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
                  <p style={{ margin: 0, fontWeight: 600, color: 'var(--red)' }}>{bodySyncView.error}</p>
                  <button type="button" onClick={handleSyncBody} style={{ marginTop: 4, padding: '4px 12px', borderRadius: 6, border: '1px solid var(--line)', background: 'var(--surface)', color: 'var(--text)', cursor: 'pointer', fontSize: 12, }} >
                    立即重试同步
                  </button>
                </div>) : bodySyncView.failed ? (<div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
                  <p role="alert" style={{ margin: 0, fontWeight: 600, color: 'var(--red)' }}>正文同步失败</p>
                  <button type="button" onClick={handleSyncBody} style={{ marginTop: 4, padding: '4px 12px', borderRadius: 6, border: '1px solid var(--line)', background: 'var(--surface)', color: 'var(--text)', cursor: 'pointer', fontSize: 12, }} >
                    立即重试同步
                  </button>
                </div>) : bodySyncView.paused ? (<div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
                  <p style={{ margin: 0, fontWeight: 600 }}>正文同步因存储配额暂停</p>
                </div>) : bodySyncView.queued || bodySyncView.processing ? (<div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
                  <RefreshCw size={18} className="spin" style={{ color: 'var(--primary)' }} />
                  <p style={{ margin: 0, fontWeight: 600, color: 'var(--text)' }}>
                    {bodySyncView.processing ? '后台正在同步邮件正文…' : '正文同步任务已排队'}
                  </p>
                </div>) : bodySyncView.pending ? (<div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
                  <p style={{ margin: 0, fontWeight: 600 }}>邮件正文尚未完成同步</p>
                  <button type="button" onClick={handleSyncBody} style={{ padding: '4px 12px', borderRadius: 6, border: '1px solid var(--line)', background: 'var(--surface)', color: 'var(--text)', cursor: 'pointer', fontSize: 12, }} >
                    立即拉取正文
                  </button>
                </div>) : (<p style={{ margin: 0, fontWeight: 600 }}>邮件正文尚未完成同步</p>)}
            </div>) : html ? (<>
              {resolvedTheme === 'dark' && mailThemeClass === 'light' && !isDarkInverted ? (<div
                  className="mail-paper-card"
                  style={{ background: 'rgb(255, 255, 255)' }}
                >
                  <iframe
                    key={`${currentMailKey}-${resolvedTheme}-original-${loadRemoteImages ? 'remote' : 'blocked'}`}
                    className="email-body email-body-frame"
                    title="邮件正文"
                    sandbox={MAIL_IFRAME_SANDBOX}
                    referrerPolicy="no-referrer"
                    srcDoc={mailSrcdoc} />
                </div>) : (<iframe
                  key={`${currentMailKey}-${resolvedTheme}-${isDarkInverted ? 'inverted' : 'normal'}-${loadRemoteImages ? 'remote' : 'blocked'}`}
                  className="email-body email-body-frame"
                  title="邮件正文"
                  sandbox={MAIL_IFRAME_SANDBOX}
                  referrerPolicy="no-referrer"
                  srcDoc={mailSrcdoc} />
              )}
            </>) : displayBody ? (<div className="email-body email-body-text" style={{ flex: 1, minHeight: 'calc(100dvh - 240px)' }}>{displayBody}</div>) : null}
            </>)}
          {(detail?.attachments || []).length > 0 && (<div data-ui="MR09" className="attachment-list" style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 18 }}>
              {detail!.attachments!.map((att, i) => { const href = att.id ? mailCoreAttachmentUrl(att.id) : undefined
                return <AttachmentLinks key={att.id || i} href={href} name={att.name || '附件'} mime={att.is_inline ? undefined : att.contentType} size={att.size ? formatFileSize(att.size) : undefined} /> })}
            </div>)}
        </div>
      </div>
    </section>) })
export default MessageReader
