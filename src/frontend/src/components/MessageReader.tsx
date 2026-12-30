import { AttachmentLinks, MessageTools } from './message_tools'
import { maskCodes } from '../lib/mask_codes'
import { CodeButtons } from './verification_codes'
import Correspondence from './correspondence'
import { memo, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Mail, MailOpen, Trash2, Flag, ArrowLeft, RefreshCw, Sun, Moon, Languages } from 'lucide-react'
import { adjacentCachedMailIds, findCachedMail, flagOptimistic, invalidateMailListQueries, invalidateMailStatsQueries, isMailListQueryKey, queryKeys, setReadOptimistic, queryClient, removeCachedMail, type MailDetail, type MailItem } from '../api/queries'
import { api } from '../api/client'
import { allowMessageRemoteImages, allowSenderRemoteImages, fetchMailCoreMessage, mailCoreAttachmentUrl, mailCoreToMailDetail, postMailCoreMessageTrash, postMailCoreSyncMessageBody, } from '../api/mailCore'
import { PopoverSurface } from '../design-system/PopoverSurface'
import { CollapseDisclosure, IconSwap } from '../design-system/motion'
import { usePopover } from '../design-system/usePopover'
import { translateSegments, TranslationNotConfiguredError, TranslationRequestError, type TranslationEnginePreference } from '../lib/translationProvider'
import { mailKey } from '../lib/mailKey'
import { applyTranslationsToHtml, extractVisibleTextSegments, joinPlainText, splitPlainText, } from '../lib/mailTranslation'
import { bodyFingerprint, readTranslationCache, writeTranslationCache } from '../lib/translationCache'
import { useMailStore } from '../store/mailStore'
import { confirmAction, errorMessage } from '../lib/actions'
import { MAIL_IFRAME_SANDBOX, buildMailSrcdoc, hasRemoteImages, isHtmlBody, prepareMailHtml, } from '../lib/mailBody'
import { formatReaderDate } from '../lib/listDate'
import { displayEmail, displayName } from '../lib/displayName'
import { formatFileSize } from '../lib/formatSize'
import { resolveTheme } from '../lib/theme'
import { logDiagnostic } from '../lib/diagnostics'
import CopyAddress from './CopyAddress'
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
const MessageReader = memo(function MessageReader() { const themePref = useMailStore((s) => s.theme)
  const resolvedTheme = resolveTheme(themePref)
  const mailBodyDarkModePref = useMailStore((s) => s.mailBodyDarkMode ?? 'smart')
  const selectedKey = useMailStore((s) => s.selectedKey)
  const setSelectedKey = useMailStore((s) => s.setSelectedKey)
  const setMobileView = useMailStore((s) => s.setMobileView)
  const [actionStatus, setActionStatus] = useState('')
  const [allowingImages, setAllowingImages] = useState(false)
  const [allowImagesError, setAllowImagesError] = useState('')
  const [prevSelectedKey, setPrevSelectedKey] = useState(selectedKey)
  if (selectedKey !== prevSelectedKey) { setPrevSelectedKey(selectedKey)
    setAllowingImages(false)
    setAllowImagesError('') }
  const allowImagesAbortRef = useRef<AbortController | null>(null)
  const viewModeOverrides = useMailStore((s) => s.viewModeOverrides)
  const setStoreViewModeOverride = useMailStore((s) => s.setViewModeOverride)
  useEffect(() => { allowImagesAbortRef.current?.abort() }, [selectedKey])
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
  const translationFingerprint = useMemo(() => (selected?.id && detail?.body ? bodyFingerprint(detail.body, detail.body_type) : null), [selected?.id, detail])
  const currentMailKey = selected ? mailKey(selected) : undefined
  const loadRemoteImages = Boolean(detail?.remote_images_allowed)
  const canAllowSender = Boolean(detail?.can_allow_sender)
  interface TranslationViewState { messageId: string
    status: 'idle' | 'loading' | 'done' | 'error'
    translatedBody: string | null
    targetLang: string
    engine: 'browser' | 'server'
    error: string | null
    notConfigured: boolean
    progress: number | null
    fingerprint?: string }
  const [translationStates, setTranslationStates] = useState<Record<string, TranslationViewState>>({})
  const [showOriginal, setShowOriginal] = useState(false)
  const translationGenerationRef = useRef(0)
  const translationAbortRef = useRef<AbortController | null>(null)
  const { open: imageMenuOpen, anchorRef: imageMenuTriggerRef, popoverRef: imageMenuRef, placement: imageMenuPlacement, transformOrigin: imageMenuOrigin, portalTarget: imageMenuPortalTarget, toggle: toggleImageMenu, hide: closeImageMenu } = usePopover<HTMLButtonElement>({ initialFocus: 'first-menuitem' })
  const currentTranslation = selected?.id ? translationStates[selected.id] : undefined
  const translationStatus = currentTranslation?.status ?? 'idle'
  const showingTranslation = currentTranslation?.status === 'done' && currentTranslation.fingerprint === translationFingerprint && !showOriginal && Boolean(currentTranslation.translatedBody)
  const displayBody = showingTranslation ? currentTranslation!.translatedBody! : body
  const handleAllowMessageImages = async () => { if (!selected?.id || !selectedKey) return
    const targetKey = selectedKey
    allowImagesAbortRef.current?.abort()
    const controller = new AbortController()
    allowImagesAbortRef.current = controller
    setAllowingImages(true)
    setAllowImagesError('')
    try { await allowMessageRemoteImages(selected.id, controller.signal)
      if (useMailStore.getState().selectedKey !== targetKey) return
      queryClient.setQueryData<MailDetail>(['detail', 'mail-core', selected.id], old => (old ? { ...old, remote_images_allowed: true } : old))
      await queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', selected.id] }) } catch (err: any) { if (err?.name === 'AbortError') return
      if (useMailStore.getState().selectedKey !== targetKey) return
      setAllowImagesError(errorMessage(err, '允许加载图片失败，请重试')) } finally { if (useMailStore.getState().selectedKey === targetKey) { setAllowingImages(false) } } }
  const handleAllowSenderImages = async () => { if (!selected?.id || !selectedKey) return
    const targetKey = selectedKey
    allowImagesAbortRef.current?.abort()
    const controller = new AbortController()
    allowImagesAbortRef.current = controller
    setAllowingImages(true)
    setAllowImagesError('')
    try { await allowSenderRemoteImages(selected.id, controller.signal)
      if (useMailStore.getState().selectedKey !== targetKey) return
      await queryClient.invalidateQueries({ queryKey: ['detail'] }) } catch (err: any) { if (err?.name === 'AbortError') return
      if (useMailStore.getState().selectedKey !== targetKey) return
      setAllowImagesError(errorMessage(err, '发件人白名单添加失败，请重试')) } finally { if (useMailStore.getState().selectedKey === targetKey) { setAllowingImages(false) } } }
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
    translationGenerationRef.current += 1
    translationAbortRef.current?.abort()
    translationAbortRef.current = null
    setTranslationStates((prev) => Object.fromEntries(Object.entries(prev).filter(([, state]) => state.status !== 'loading'),))
    setShowOriginal(false)
    closeImageMenu(false) }, [selectedKey, closeImageMenu])
  // oxlint-enable react/set-state-in-effect
  // oxlint-disable react/set-state-in-effect -- hydrate the persisted translation for the selected message.
  useEffect(() => { if (!selected?.id || !translationFingerprint) return
    const messageId = selected.id
    const cached = readTranslationCache(messageId, translationFingerprint)
    setTranslationStates((prev) => { const current = prev[messageId]
      if (current?.status === 'done' && current.fingerprint && current.fingerprint !== translationFingerprint) { const next = { ...prev }
        delete next[messageId]
        return next }
      if (!cached) return prev
      if (current && current.status !== 'idle') return prev
      return { ...prev, [messageId]: { messageId, status: 'done', translatedBody: cached.translatedBody, targetLang: cached.targetLang, engine: cached.engine, error: null, notConfigured: false, progress: null, fingerprint: translationFingerprint, }, } }) }, [selected?.id, translationFingerprint])
  // oxlint-enable react/set-state-in-effect
  useEffect(() => { if (canAutoSyncBody && selected?.id) {
      if (autoSyncedMsgIdRef.current !== selected.id) { autoSyncedMsgIdRef.current = selected.id
        void handleSyncBody() } } }, [canAutoSyncBody, handleSyncBody, selected?.id])
  const preparedMailHtml = useMemo(() => (displayBody && html ? prepareMailHtml(displayBody, detail?.attachments, detail?.remote_images, detail?.color_scheme_hint) : null),
    [displayBody, html, detail?.attachments, detail?.remote_images, detail?.color_scheme_hint],)
  const mailThemeClass = html ? preparedMailHtml?.classification ?? 'plain' : 'plain'
  const currentOverride = currentMailKey ? viewModeOverrides[currentMailKey] : undefined
  const effectiveBodyDarkMode = currentOverride ?? mailBodyDarkModePref
  const isLightMail = mailThemeClass === 'light'
  const isDarkInverted = resolvedTheme === 'dark' && isLightMail && effectiveBodyDarkMode === 'smart'
  const showDarkToggle = resolvedTheme === 'dark' && Boolean(html) && isLightMail
  const mailSrcdoc = useMemo(() => (displayBody && preparedMailHtml
      ? buildMailSrcdoc(displayBody, { loadRemoteImages, theme: resolvedTheme, classification: preparedMailHtml.classification, preparedHtml: preparedMailHtml, darkModeInvert: isDarkInverted, })
      : ''), [displayBody, loadRemoteImages, preparedMailHtml, resolvedTheme, isDarkInverted],)
  const handleTranslate = async () => { if (!selected?.id || !detail || !body || translationStatus === 'loading') return
    const targetMsgId = selected.id
    if (translationEngine === null) { if (!settingsQuery.isPending) void settingsQuery.refetch()
      setTranslationStates((prev) => ({ ...prev, [targetMsgId]: { messageId: targetMsgId, status: 'error', translatedBody: null, targetLang: '', engine: 'browser', error: settingsQuery.isError ? '翻译设置加载失败，请重试。' : '翻译设置加载中，请稍后重试。', notConfigured: false, progress: null, } }))
      return }
    const generation = ++translationGenerationRef.current
    translationAbortRef.current?.abort()
    const controller = new AbortController()
    translationAbortRef.current = controller
    const isCurrent = () => selectedIdRef.current === targetMsgId && translationGenerationRef.current === generation
    let segments: string[]
    try { segments = html ? extractVisibleTextSegments(preparedMailHtml?.sanitizedHtml ?? '') : splitPlainText(body).segments } catch { return }
    if (segments.length === 0) { setTranslationStates((prev) => ({ ...prev, [targetMsgId]: { messageId: targetMsgId, status: 'error', translatedBody: null,
          targetLang: '', engine: 'browser', error: '正文没有可翻译的文字。', notConfigured: false, progress: null, }, }))
      return }
    setTranslationStates((prev) => ({ ...prev, [targetMsgId]: { messageId: targetMsgId, status: 'loading', translatedBody: null,
        targetLang: '', engine: 'browser', error: null, notConfigured: false, progress: null, }, }))
    try { const outcome = await translateSegments(segments, targetMsgId, controller.signal, (progress) => { if (controller.signal.aborted || !isCurrent()) return
          const ratio = progress.total ? progress.loaded / progress.total : progress.loaded
          setTranslationStates((prev) => { const current = prev[targetMsgId]
            if (!current || current.status !== 'loading') return prev
            return { ...prev, [targetMsgId]: { ...current, progress: Math.max(0, Math.min(1, ratio)) } } }) }, translationEngine,)
      if (controller.signal.aborted || !isCurrent()) return
      const { translations, targetLang, engine } = outcome
      let translatedBody: string
      if (html) { translatedBody = applyTranslationsToHtml(preparedMailHtml!.sanitizedHtml, translations) } else { translatedBody = joinPlainText(translations, splitPlainText(body).separators) }
      if (translationFingerprint) writeTranslationCache(targetMsgId, translationFingerprint, { translatedBody, targetLang, engine })
      setTranslationStates((prev) => ({ ...prev, [targetMsgId]: { messageId: targetMsgId, status: 'done', translatedBody, targetLang, engine, error: null, notConfigured: false, progress: null, fingerprint: translationFingerprint ?? undefined, }, }))
      setShowOriginal(false) } catch (err) { if (controller.signal.aborted || !isCurrent()) return
      const notConfigured = err instanceof TranslationNotConfiguredError
      setTranslationStates((prev) => ({ ...prev, [targetMsgId]: { messageId: targetMsgId, status: 'error', translatedBody: null, targetLang: '', engine: 'browser',
          error: err instanceof TranslationRequestError ? err.message : '翻译失败，请重试。', notConfigured, progress: null, }, })) } }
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
    try { await postMailCoreMessageTrash(selected.id)
      setActionStatus('')
      removeCachedMail([mailKey(selected)])
      setSelectedKey(null)
      await Promise.all([invalidateMailListQueries(), invalidateMailStatsQueries()]) } catch (err) { setActionStatus(errorMessage(err, '删除失败')) } }
  async function toggleFlagged() { if (!selected) return
    try { await flagOptimistic(selected, !selected.is_flagged)
      updateLinked(selected.id, { is_flagged: !selected.is_flagged })
      setActionStatus('') } catch (err) { setActionStatus(errorMessage(err, '标记失败')) } }
  return (<section className="reader-pane" aria-label="邮件正文">
      <div data-ui="MR01" className="reader-toolbar app-toolbar">
        <button className="reader-action mobile-only" title="返回列表" aria-label="返回列表" onClick={() => setMobileView('list')}><ArrowLeft size={18} /></button>
        <div className="reader-location app-toolbar-primary"><CopyAddress address={selected.accountEmail}>{selected.accountEmail}</CopyAddress></div>
        <div className="reader-toolbar-actions app-toolbar-actions">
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
        </div>
      </div>
      <div className="reader-scroll">
        <div data-ui="MR08" className="message-paper">
          <div data-ui="MR05" className="detail-subject">{maskCodes(detail?.subject || selected.subject, detail?.codes ?? selected.codes, hideCodes)}</div>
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
          <div style={{ color: 'var(--muted)', fontSize: 11, marginBottom: 4, overflowWrap: 'anywhere' }}>
            {senderAddress ? <>发件人：<CopyAddress address={senderAddress}>{senderAddress}</CopyAddress><button className="sort-btn" onClick={() => {
              const state = useMailStore.getState()
              const scroll = document.querySelector('.message-list')?.scrollTop ?? 0
              useMailStore.setState({ quickSender: state.quickSender ?? { query: state.search, scroll, filter: state.listFilter, newest: state.sortNewest },
                search: senderAddress, selectedIds: [], mobileView: 'list' })
            }}>同发件人</button></> : ''}
          </div>
          {detail && (<div data-ui="MR07" style={{ color: 'var(--muted)', fontSize: 11, marginBottom: hasCc ? 4 : 16, overflowWrap: 'anywhere' }}>
              收件人：<RecipientList raw={detail.to} addresses={detail.toAddresses} />
            </div>)}
          {hasCc && detail && (
            <div style={{ color: 'var(--muted)', fontSize: 11, marginBottom: 16, overflowWrap: 'anywhere' }}>抄送：<RecipientList raw={detail.cc} addresses={detail.ccAddresses} /></div>)}
          <MessageTools key={"source-" + selected.id} id={selected.id} syncing={sourceSyncing} />
          <CodeButtons key={selected.id} codes={detail ? detail.codes : selected.codes} />
          {detail && !isPendingArchive && <Correspondence id={selected.id} key={selected.id} />}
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
              <CollapseDisclosure open={Boolean(!loadRemoteImages && preparedMailHtml && hasRemoteImages(preparedMailHtml.sanitizedHtml))}>
                {!loadRemoteImages && preparedMailHtml && hasRemoteImages(preparedMailHtml.sanitizedHtml) && (<div data-ui="MR12" className="remote-image-notice" role="status" aria-label="远程图片已拦截">
                    <span className="remote-image-notice-label">远程图片已拦截</span>
                    <span data-ui="MR13" className="remote-image-split">
                      <button type="button" className="remote-image-main" disabled={allowingImages} onClick={handleAllowMessageImages} >加载图片</button>
                      {canAllowSender && (<>
                          <button ref={imageMenuTriggerRef} type="button" className="remote-image-arrow" aria-label="更多图片选项" aria-haspopup="menu" aria-expanded={imageMenuOpen} disabled={allowingImages} onClick={toggleImageMenu} >▾</button>
                          <PopoverSurface controller={{ open: imageMenuOpen, popoverRef: imageMenuRef, placement: imageMenuPlacement, transformOrigin: imageMenuOrigin, portalTarget: imageMenuPortalTarget }} className="remote-image-menu" role="menu">
                            <button
                              type="button"
                              role="menuitem"
                              disabled={allowingImages}
                              onClick={() => { closeImageMenu()
                                void handleAllowSenderImages() }}
                            >始终加载此发件人的图片</button>
                          </PopoverSurface>
                        </>)}
                    </span>
                    {allowImagesError && (<span className="remote-image-error" role="alert">{allowImagesError}</span>)}
                  </div>)}
              </CollapseDisclosure>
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
