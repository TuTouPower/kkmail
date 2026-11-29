import { memo, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Mail, MailOpen, Trash2, Flag, ArrowLeft, RefreshCw, Sun, Moon } from 'lucide-react'
import { findCachedMail, flagOptimistic, invalidateMailListQueries, invalidateMailStatsQueries, isMailListQueryKey, setReadOptimistic, queryClient, removeCachedMail, type MailDetail, type MailItem } from '../api/queries'
import {
  allowMessageRemoteImages,
  allowSenderRemoteImages,
  fetchMailCoreMessage,
  mailCoreAttachmentUrl,
  mailCoreToMailDetail,
  postMailCoreMessageTrash,
  postMailCoreSyncMessageBody,
  translateMessage,
} from '../api/mailCore'
import { translateInBrowser } from '../lib/browserTranslation'
import { mailKey } from '../lib/mailKey'
import {
  applyTranslationsToHtml,
  extractVisibleTextSegments,
  joinPlainText,
  splitPlainText,
} from '../lib/mailTranslation'
import { useMailStore } from '../store/mailStore'
import { confirmAction, errorMessage } from '../lib/actions'
import {
  MAIL_IFRAME_SANDBOX,
  buildMailSrcdoc,
  hasRemoteImages,
  isHtmlBody,
  prepareMailHtml,
} from '../lib/mailBody'
import { formatReaderDate } from '../lib/listDate'
import { displayEmail, displayName } from '../lib/displayName'
import { formatFileSize } from '../lib/formatSize'
import { resolveTheme } from '../lib/theme'
import { logDiagnostic } from '../lib/diagnostics'
import CopyAddress from './CopyAddress'

type RecipientAddress = { name: string | null; address: string | null; text?: string | null }

function formatRecipientName(name: string): string {
  return /[",]/.test(name) ? `"${name.replace(/(["\\])/g, '\\$1')}"` : name
}

function RecipientList({ raw, addresses }: { raw?: string; addresses?: RecipientAddress[] }) {
  if (!addresses?.length) return <>{raw || ''}</>
  return <>
    {addresses.map((recipient, index) => <span key={`${recipient.address || recipient.text || recipient.name || 'recipient'}-${index}`}>
      {index > 0 ? ', ' : ''}
      {recipient.address ? <>
        {recipient.name ? `${formatRecipientName(recipient.name)} <` : ''}
        <CopyAddress address={recipient.address}>{recipient.address}</CopyAddress>
        {recipient.name ? '>' : ''}
      </> : recipient.text || recipient.name || ''}
    </span>)}
  </>
}

/**
 * F1: stable subscribe/getSnapshot for the selected-mail snapshot.
 * Previously both were inline closures: React unsubscribed/resubscribed
 * on every render, and findCachedMail (a full scan of every cached list)
 * ran several times per frame — getSnapshot is called repeatedly by
 * React and the render body scanned again for `selected`. Now the
 * subscribe identity is stable, cache events only bump a version, and
 * the scan result is memoized per (selectedKey, version) and shared by
 * getSnapshot and the render body.
 */
type SelectedMailSnapshot = {
  key: string | null
  version: number
  snap: string
  mail: MailItem | undefined
}

function useSelectedMail(selectedKey: string | null): MailItem | undefined {
  const versionRef = useRef(0)
  const memoRef = useRef<SelectedMailSnapshot | null>(null)
  const subscribe = useCallback((cb: () => void) => queryClient.getQueryCache().subscribe((event) => {
    if (!isMailListQueryKey(event?.query?.queryKey)) return
    versionRef.current += 1
    cb()
  }), [])
  const getSnapshot = useCallback((): SelectedMailSnapshot => {
    const version = versionRef.current
    const memo = memoRef.current
    if (memo && memo.key === selectedKey && memo.version === version) return memo
    const mail = findCachedMail(selectedKey)
    // A123: the snapshot is the re-render signal, so it must cover every
    // field the reader renders (from/date/accountEmail/has_attachments/…),
    // not just id/is_flagged/is_read/subject. Serializing the whole row
    // keeps any current or future cached field change visible to React.
    const snap = mail ? JSON.stringify(mail) : ''
    if (memo && memo.key === selectedKey && memo.snap === snap) {
      // Unrelated cache event: keep the previous object so React bails out.
      memo.version = version
      return memo
    }
    const next = { key: selectedKey, version, snap, mail }
    memoRef.current = next
    return next
  }, [selectedKey])
  const snapshot = useSyncExternalStore(subscribe, getSnapshot)
  return snapshot.mail
}

const MessageReader = memo(function MessageReader() {
  const themePref = useMailStore((s) => s.theme)
  const resolvedTheme = resolveTheme(themePref)
  const mailBodyDarkModePref = useMailStore((s) => s.mailBodyDarkMode ?? 'smart')
  const selectedKey = useMailStore((s) => s.selectedKey)
  const setSelectedKey = useMailStore((s) => s.setSelectedKey)
  const setMobileView = useMailStore((s) => s.setMobileView)
  const [actionStatus, setActionStatus] = useState('')
  const [allowingImages, setAllowingImages] = useState(false)
  const [allowImagesError, setAllowImagesError] = useState('')
  const [prevSelectedKey, setPrevSelectedKey] = useState(selectedKey)
  if (selectedKey !== prevSelectedKey) {
    setPrevSelectedKey(selectedKey)
    setAllowingImages(false)
    setAllowImagesError('')
  }
  const allowImagesAbortRef = useRef<AbortController | null>(null)
  const viewModeOverrides = useMailStore((s) => s.viewModeOverrides)
  const setStoreViewModeOverride = useMailStore((s) => s.setViewModeOverride)

  useEffect(() => {
    allowImagesAbortRef.current?.abort()
  }, [selectedKey])

  // Re-render when the selected mail's cached fields change (optimistic
  // flag/read/delete), not on every query-cache event.
  const selected = useSelectedMail(selectedKey)

  const detailQuery = useQuery({
    queryKey: selected
      ? ['detail', 'mail-core', selected.id]
      : ['detail', 'none'],
    queryFn: async ({ signal }) => {
      const d = await fetchMailCoreMessage(selected!.id, signal)
      return mailCoreToMailDetail(d)
    },
    retry: false,
    enabled: !!selected?.id,
    // Never keep the previous message body while switching selection.
    placeholderData: undefined,
  })
  useEffect(() => {
    if (!detailQuery.error || !selected?.id) return
    logDiagnostic('error', 'api', '邮件详情加载失败', {
      message_id: selected.id,
      error: errorMessage(detailQuery.error, '未知详情错误'),
    })
  }, [detailQuery.error, selected?.id])

  const detail = detailQuery.data
  const senderDisplay = detail?.from || selected?.from || ''
  const senderAddress = detail?.fromAddress || displayEmail(senderDisplay)
  const hasCc = Boolean(detail?.cc || detail?.ccAddresses?.length)
  const body = detail?.body || ''
  const html = Boolean(detail?.body && isHtmlBody(detail.body_type))
  const currentMailKey = selected ? mailKey(selected) : undefined
  const loadRemoteImages = Boolean(detail?.remote_images_allowed)
  const canAllowSender = Boolean(detail?.can_allow_sender)

  interface TranslationViewState {
    messageId: string
    status: 'idle' | 'loading' | 'done' | 'error'
    translatedBody: string | null
    targetLang: string
    engine: 'browser' | 'server'
    error: string | null
    notConfigured: boolean
  }
  const [translationStates, setTranslationStates] = useState<Record<string, TranslationViewState>>({})
  const [showOriginal, setShowOriginal] = useState(false)
  const translationGenerationRef = useRef(0)
  const translationAbortRef = useRef<AbortController | null>(null)
  const [imageMenuOpen, setImageMenuOpen] = useState(false)
  const imageMenuRef = useRef<HTMLDivElement | null>(null)
  const imageMenuTriggerRef = useRef<HTMLButtonElement | null>(null)

  const currentTranslation = selected?.id ? translationStates[selected.id] : undefined
  const translationStatus = currentTranslation?.status ?? 'idle'
  const showingTranslation = currentTranslation?.status === 'done' && !showOriginal && Boolean(currentTranslation.translatedBody)
  const displayBody = showingTranslation ? currentTranslation!.translatedBody! : body

  useEffect(() => {
    if (!imageMenuOpen) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      setImageMenuOpen(false)
      imageMenuTriggerRef.current?.focus()
    }
    const onPointerDown = (event: PointerEvent) => {
      if (!imageMenuRef.current?.contains(event.target as Node)) setImageMenuOpen(false)
    }
    document.addEventListener('keydown', onKeyDown, true)
    document.addEventListener('pointerdown', onPointerDown, true)
    return () => {
      document.removeEventListener('keydown', onKeyDown, true)
      document.removeEventListener('pointerdown', onPointerDown, true)
    }
  }, [imageMenuOpen])

  const openImageMenu = () => {
    setImageMenuOpen(true)
    requestAnimationFrame(() => {
      imageMenuRef.current?.querySelector<HTMLButtonElement>('button')?.focus()
    })
  }

  const handleAllowMessageImages = async () => {
    if (!selected?.id || !selectedKey) return
    const targetKey = selectedKey
    allowImagesAbortRef.current?.abort()
    const controller = new AbortController()
    allowImagesAbortRef.current = controller
    setAllowingImages(true)
    setAllowImagesError('')
    try {
      await allowMessageRemoteImages(selected.id, controller.signal)
      if (useMailStore.getState().selectedKey !== targetKey) return
      queryClient.setQueryData<MailDetail>(
        ['detail', 'mail-core', selected.id],
        old => (old ? { ...old, remote_images_allowed: true } : old)
      )
      await queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', selected.id] })
    } catch (err: any) {
      if (err?.name === 'AbortError') return
      if (useMailStore.getState().selectedKey !== targetKey) return
      setAllowImagesError(errorMessage(err, '允许加载图片失败，请重试'))
    } finally {
      if (useMailStore.getState().selectedKey === targetKey) {
        setAllowingImages(false)
      }
    }
  }

  const handleAllowSenderImages = async () => {
    if (!selected?.id || !selectedKey) return
    const targetKey = selectedKey
    allowImagesAbortRef.current?.abort()
    const controller = new AbortController()
    allowImagesAbortRef.current = controller
    setAllowingImages(true)
    setAllowImagesError('')
    try {
      await allowSenderRemoteImages(selected.id, controller.signal)
      if (useMailStore.getState().selectedKey !== targetKey) return
      await queryClient.invalidateQueries({ queryKey: ['detail'] })
    } catch (err: any) {
      if (err?.name === 'AbortError') return
      if (useMailStore.getState().selectedKey !== targetKey) return
      setAllowImagesError(errorMessage(err, '发件人白名单添加失败，请重试'))
    } finally {
      if (useMailStore.getState().selectedKey === targetKey) {
        setAllowingImages(false)
      }
    }
  }

  const isPendingArchive = Boolean(
    detail && !detail.parse_error && !detail.body && detail.is_archived === false,
  )
  const archiveState = detail?.archive_state
  const archiveHasError = Boolean(detail?.archive_has_error || archiveState === 'archive_failed')
  const archivePaused = archiveState === 'archive_paused_quota'
  const archiveProcessing = archiveState === 'archive_in_progress'

  // Body-submit state is bound to {message_id, request_generation}: every
  // submission gets a fresh generation and selection changes invalidate all
  // older generations, so a late result (even for an A→B→A reselection of the
  // same message) can never write state for the current selection.
  interface BodySyncState {
    messageId: string
    generation: number
    syncing: boolean
    queued: boolean
    error: string | null
  }
  const [bodySync, setBodySync] = useState<BodySyncState | null>(null)
  const bodySyncGenerationRef = useRef(0)
  const bodySyncAbortRef = useRef<AbortController | null>(null)
  const selectedIdRef = useRef<string | null>(null)
  const autoSyncedMsgIdRef = useRef<string | null>(null)

  useEffect(() => {
    selectedIdRef.current = selected?.id ?? null
  }, [selected?.id])

  // Rendering also filters by the current message: state recorded for another
  // message is invisible even before the selection-change cleanup runs.
  const currentBodySync = bodySync && selected?.id && bodySync.messageId === selected.id ? bodySync : null
  const syncingBody = currentBodySync?.syncing ?? false
  const syncQueued = currentBodySync?.queued ?? false
  const syncError = currentBodySync?.error ?? null

  const handleSyncBody = useCallback(async () => {
    if (!selected?.id || syncingBody) return
    const targetMsgId = selected.id
    const generation = ++bodySyncGenerationRef.current
    bodySyncAbortRef.current?.abort()
    const controller = new AbortController()
    bodySyncAbortRef.current = controller
    const isCurrent = () =>
      selectedIdRef.current === targetMsgId && bodySyncGenerationRef.current === generation
    setBodySync({ messageId: targetMsgId, generation, syncing: true, queued: false, error: null })
    try {
      const res = await postMailCoreSyncMessageBody(targetMsgId, controller.signal)
      if (!isCurrent()) return
      setBodySync({
        messageId: targetMsgId,
        generation,
        syncing: false,
        queued: res.status !== 'complete',
        error: null,
      })
      void queryClient.invalidateQueries({ queryKey: ['detail', 'mail-core', targetMsgId] })
    } catch (err) {
      if (controller.signal.aborted || !isCurrent()) return
      setBodySync({
        messageId: targetMsgId,
        generation,
        syncing: false,
        queued: false,
        error: errorMessage(err, '同步邮件正文失败'),
      })
    }
  }, [selected, syncingBody])

  // oxlint-disable react/set-state-in-effect -- clear request state from the previously selected message.
  useEffect(() => {
    // Invalidate every in-flight generation and cancel its network wait; a
    // request that already reached the server still completes in the
    // background, but its result is generation-checked away above.
    bodySyncGenerationRef.current += 1
    bodySyncAbortRef.current?.abort()
    bodySyncAbortRef.current = null
    setBodySync(null)
    autoSyncedMsgIdRef.current = null
    translationGenerationRef.current += 1
    translationAbortRef.current?.abort()
    translationAbortRef.current = null
    // Drop only in-flight (loading) entries so a message revisited mid-request
    // never stays stuck on "翻译中…" with a disabled button. Completed/error
    // entries stay as the session cache.
    setTranslationStates((prev) => Object.fromEntries(
      Object.entries(prev).filter(([, state]) => state.status !== 'loading'),
    ))
    setShowOriginal(false)
    setImageMenuOpen(false)
  }, [selectedKey])
  // oxlint-enable react/set-state-in-effect

  useEffect(() => {
    if (
      isPendingArchive
      && !detailQuery.isLoading
      && !syncingBody
      && !syncQueued
      && !syncError
      && !archiveHasError
      && !archivePaused
      && selected?.id
    ) {
      if (autoSyncedMsgIdRef.current !== selected.id) {
        autoSyncedMsgIdRef.current = selected.id
        void handleSyncBody()
      }
    }
  }, [isPendingArchive, detailQuery.isLoading, syncingBody, syncQueued, syncError, archiveHasError, archivePaused, handleSyncBody, selected?.id])
  // A255: only HTML bodies need DOMPurify sanitization + colour
  // classification (for the iframe path); a plain-text body is rendered
  // as text and must not pay for — or be altered by — that pipeline.
  const preparedMailHtml = useMemo(
    () => (displayBody && html ? prepareMailHtml(displayBody, detail?.attachments, detail?.remote_images) : null),
    [displayBody, html, detail?.attachments, detail?.remote_images],
  )
  const mailThemeClass = html ? preparedMailHtml?.classification ?? 'plain' : 'plain'

  const currentOverride = currentMailKey ? viewModeOverrides[currentMailKey] : undefined
  const effectiveBodyDarkMode = currentOverride ?? mailBodyDarkModePref

  const isLightMail = mailThemeClass === 'light'
  const isDarkInverted = resolvedTheme === 'dark' && isLightMail && effectiveBodyDarkMode === 'smart'
  const showDarkToggle = resolvedTheme === 'dark' && Boolean(html) && isLightMail

  const mailSrcdoc = useMemo(
    () => (displayBody && preparedMailHtml
      ? buildMailSrcdoc(displayBody, {
          loadRemoteImages,
          theme: resolvedTheme,
          classification: preparedMailHtml.classification,
          preparedHtml: preparedMailHtml,
          darkModeInvert: isDarkInverted,
        })
      : ''),
    [displayBody, loadRemoteImages, preparedMailHtml, resolvedTheme, isDarkInverted],
  )

  const handleTranslate = async () => {
    if (!selected?.id || !detail || !body || translationStatus === 'loading') return
    const targetMsgId = selected.id
    const generation = ++translationGenerationRef.current
    translationAbortRef.current?.abort()
    const controller = new AbortController()
    translationAbortRef.current = controller
    const isCurrent = () =>
      selectedIdRef.current === targetMsgId && translationGenerationRef.current === generation

    let segments: string[]
    try {
      segments = html
        ? extractVisibleTextSegments(preparedMailHtml?.sanitizedHtml ?? '')
        : splitPlainText(body).segments
    } catch {
      return
    }
    if (segments.length === 0) {
      setTranslationStates((prev) => ({
        ...prev,
        [targetMsgId]: {
          messageId: targetMsgId, status: 'error', translatedBody: null,
          targetLang: '', engine: 'browser', error: '正文没有可翻译的文字。', notConfigured: false,
        },
      }))
      return
    }

    setTranslationStates((prev) => ({
      ...prev,
      [targetMsgId]: {
        messageId: targetMsgId, status: 'loading', translatedBody: null,
        targetLang: '', engine: 'browser', error: null, notConfigured: false,
      },
    }))
    try {
      // On-device first: supported desktop browsers translate without sending
      // body text anywhere. Unsupported / failed paths fall back to the server.
      const browserTranslations = await translateInBrowser(segments)
      if (controller.signal.aborted || !isCurrent()) return

      let translations: string[]
      let targetLang: string
      let engine: 'browser' | 'server'
      if (browserTranslations) {
        translations = browserTranslations
        targetLang = 'zh-CN'
        engine = 'browser'
      } else {
        const result = await translateMessage(targetMsgId, segments, controller.signal)
        if (controller.signal.aborted || !isCurrent()) return
        translations = result.translations
        targetLang = result.target_lang
        engine = 'server'
      }
      let translatedBody: string
      if (html) {
        translatedBody = applyTranslationsToHtml(preparedMailHtml!.sanitizedHtml, translations)
      } else {
        translatedBody = joinPlainText(translations, splitPlainText(body).separators)
      }
      setTranslationStates((prev) => ({
        ...prev,
        [targetMsgId]: {
          messageId: targetMsgId, status: 'done', translatedBody,
          targetLang, engine, error: null, notConfigured: false,
        },
      }))
      setShowOriginal(false)
    } catch (err) {
      if (controller.signal.aborted || !isCurrent()) return
      const notConfigured = (err as { status?: number })?.status === 503
      setTranslationStates((prev) => ({
        ...prev,
        [targetMsgId]: {
          messageId: targetMsgId,
          status: 'error',
          translatedBody: null,
          targetLang: '',
          engine: 'browser',
          error: notConfigured
            ? '当前浏览器不支持端侧翻译，且部署未配置翻译服务。'
            : '翻译失败，请重试。',
          notConfigured,
        },
      }))
    }
  }

  if (!selected) {
    return (
      <section className="reader-pane" aria-label="邮件正文">
        <div className="reader-toolbar"><div className="reader-location">未选择邮件</div></div>
        <div className="reader-scroll">
          <div data-ui="MR10" className="no-message">
            <strong>未选择邮件</strong>
            <span>从邮件列表中选择一封邮件以查看内容。</span>
          </div>
        </div>
      </section>
    )
  }

  async function toggleReadCurrent() {
    if (!selected) return
    try {
      await setReadOptimistic([selected], !selected.is_read)
      setActionStatus('')
    } catch (err) {
      setActionStatus(errorMessage(err, '标记失败'))
    }
  }

  async function trashCurrent() {
    if (!selected) return
    if (!confirmAction(`将「${selected.subject}」移到废纸篓？`)) return
    try {
      await postMailCoreMessageTrash(selected.id)
      setActionStatus('')
      removeCachedMail([mailKey(selected)])
      setSelectedKey(null)
      await Promise.all([invalidateMailListQueries(), invalidateMailStatsQueries()])
    } catch (err) {
      setActionStatus(errorMessage(err, '删除失败'))
    }
  }

  async function toggleFlagged() {
    if (!selected) return
    try {
      await flagOptimistic(selected, !selected.is_flagged)
      setActionStatus('')
    } catch (err) {
      setActionStatus(errorMessage(err, '标记失败'))
    }
  }

  return (
    <section className="reader-pane" aria-label="邮件正文">
      <div data-ui="MR01" className="reader-toolbar app-toolbar">
        <button className="reader-action mobile-only" title="返回列表" aria-label="返回列表" onClick={() => setMobileView('list')}><ArrowLeft size={18} /></button>
        <div className="reader-location app-toolbar-primary"><CopyAddress address={selected.accountEmail}>{selected.accountEmail}</CopyAddress></div>
        <div className="reader-toolbar-actions app-toolbar-actions">
          {showDarkToggle && (
            <button
              data-ui="MR11"
              className="reader-action"
              title={isDarkInverted ? '查看原样视图' : '切换至深色视图'}
              aria-label="切换原样/深色视图"
              onClick={() => {
                if (!currentMailKey) return
                const nextMode = isDarkInverted ? 'original' : 'smart'
                setStoreViewModeOverride(currentMailKey, nextMode)
              }}
            >
              {isDarkInverted ? <Sun size={18} /> : <Moon size={18} />}
            </button>
          )}
          <button
            data-ui="MR02"
            className="reader-action"
            title={selected.is_read ? '标为未读' : '标为已读'}
            aria-label={selected.is_read ? '标为未读' : '标为已读'}
            onClick={toggleReadCurrent}
          >
            {selected.is_read ? <Mail size={18} /> : <MailOpen size={18} />}
          </button>
          <button data-ui="MR04" className="reader-action" title="移到废纸篓（删除）" aria-label="移到废纸篓（删除）" onClick={trashCurrent}><Trash2 size={18} /></button>
          <button
            data-ui="MR03"
            className="reader-action"
            title={selected.is_flagged ? '取消标记' : '标记邮件'}
            aria-label={selected.is_flagged ? '取消标记' : '标记邮件'}
            aria-pressed={selected.is_flagged ?? 'mixed'}
            onClick={toggleFlagged}
          ><Flag size={18} /></button>
        </div>
      </div>
      <div className="reader-scroll">
        <div data-ui="MR08" className="message-paper">
          <div data-ui="MR05" className="detail-subject">{detail?.subject || selected.subject}</div>
          <div className="detail-sender-line" style={{ fontSize: 12, marginBottom: 8, display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 4 }}>
            <strong data-ui="MR06">{displayName(senderDisplay)}</strong>
            <span style={{ color: 'var(--muted)' }}> · {formatReaderDate(detail ? detail.date : selected.date)}</span>
            {detail && body && (
              <span data-ui="MR14" className="reader-translation-controls">
                {translationStatus !== 'done' && (
                  <button
                    type="button"
                    className="reader-inline-action"
                    disabled={translationStatus === 'loading'}
                    onClick={handleTranslate}
                  >
                    {translationStatus === 'loading'
                      ? '翻译中…'
                      : currentTranslation?.status === 'error' && !currentTranslation.notConfigured
                        ? '重试'
                        : '翻译'}
                  </button>
                )}
                {translationStatus === 'done' && currentTranslation?.translatedBody && (
                  <button
                    type="button"
                    className="reader-inline-action"
                    onClick={() => setShowOriginal((value) => !value)}
                  >
                    {showOriginal ? '看译文' : '看原文'}
                  </button>
                )}
                {showingTranslation && (
                  <span data-ui="MR15" className="reader-translation-lang">
                    译文 · {currentTranslation!.targetLang === 'zh-CN' ? '简体中文' : currentTranslation!.targetLang}
                    {currentTranslation!.engine === 'browser' ? ' · 本机' : ' · 服务'}
                  </span>
                )}
              </span>
            )}
          </div>
          {currentTranslation?.status === 'error' && (
            <div role="status" className="reader-translation-error">{currentTranslation.error}</div>
          )}
          <div style={{ color: 'var(--muted)', fontSize: 11, marginBottom: 4, overflowWrap: 'anywhere' }}>
            {senderAddress ? <>发件人：<CopyAddress address={senderAddress}>{senderAddress}</CopyAddress></> : ''}
          </div>
          {detail && (
            <div data-ui="MR07" style={{ color: 'var(--muted)', fontSize: 11, marginBottom: hasCc ? 4 : 16, overflowWrap: 'anywhere' }}>
              收件人：<RecipientList raw={detail.to} addresses={detail.toAddresses} />
            </div>
          )}
          {hasCc && detail && (
            <div style={{ color: 'var(--muted)', fontSize: 11, marginBottom: 16, overflowWrap: 'anywhere' }}>抄送：<RecipientList raw={detail.cc} addresses={detail.ccAddresses} /></div>
          )}
          {actionStatus && <div role="status" style={{ color: 'var(--red)', fontSize: 12, marginBottom: 8 }}>{actionStatus}</div>}
          {detailQuery.isLoading ? (
            <div style={{ color: 'var(--muted)' }}>正在加载正文…</div>
          ) : detailQuery.error ? (
            <div role="alert" style={{ color: 'var(--red)' }}>邮件正文加载失败，请稍后重试。</div>
          ) : (
            <>
              {detail?.parse_error && (
                <div
                  data-ui="MR-PARSE-ERROR"
                  role="alert"
                  className="parse-error-placeholder"
                  style={{
                    padding: '16px',
                    textAlign: 'center',
                    color: 'var(--red)',
                    background: 'var(--surface-2)',
                    borderRadius: 8,
                    fontSize: 13,
                    marginBottom: body ? 16 : 0,
                    border: '1px solid var(--line)',
                  }}
                >
                  <p style={{ margin: '0 0 8px 0', fontWeight: 600 }}>邮件解析失败</p>
                  <p style={{ margin: 0, fontSize: 12, color: 'var(--muted)', overflowWrap: 'anywhere' }}>{detail.parse_error}</p>
                </div>
              )}
              {!body && !detail?.parse_error && detail?.is_archived === false ? (
            <div
              className="empty-body-placeholder"
              style={{
                padding: '32px 16px',
                textAlign: 'center',
                color: 'var(--muted)',
                background: 'var(--surface-2)',
                borderRadius: 8,
                fontSize: 13,
              }}
            >
              {syncingBody ? (
                <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
                  <RefreshCw size={18} className="spin" style={{ color: 'var(--primary)' }} />
                  <p style={{ margin: 0, fontWeight: 600, color: 'var(--text)' }}>正在提交正文同步任务…</p>
                  <p style={{ margin: 0, fontSize: 12 }}>任务提交后由后台归档 Worker 拉取完整原文。</p>
                </div>
              ) : syncError ? (
                <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
                  <p style={{ margin: 0, fontWeight: 600, color: 'var(--red)' }}>{syncError}</p>
                  <button
                    type="button"
                    onClick={handleSyncBody}
                    style={{
                      marginTop: 4,
                      padding: '4px 12px',
                      borderRadius: 6,
                      border: '1px solid var(--line)',
                      background: 'var(--surface)',
                      color: 'var(--text)',
                      cursor: 'pointer',
                      fontSize: 12,
                    }}
                  >
                    立即重试同步
                  </button>
                </div>
              ) : archiveHasError ? (
                <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
                  <p role="alert" style={{ margin: 0, fontWeight: 600, color: 'var(--red)' }}>正文同步失败</p>
                  <p style={{ margin: 0, fontSize: 12 }}>后台未能完成正文归档，可重新提交任务。</p>
                  <button
                    type="button"
                    onClick={handleSyncBody}
                    style={{
                      marginTop: 4,
                      padding: '4px 12px',
                      borderRadius: 6,
                      border: '1px solid var(--line)',
                      background: 'var(--surface)',
                      color: 'var(--text)',
                      cursor: 'pointer',
                      fontSize: 12,
                    }}
                  >
                    立即重试同步
                  </button>
                </div>
              ) : archivePaused ? (
                <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
                  <p style={{ margin: 0, fontWeight: 600 }}>正文同步因存储配额暂停</p>
                  <p style={{ margin: 0, fontSize: 12 }}>释放存储空间后，后台任务会继续处理。</p>
                </div>
              ) : syncQueued || archiveProcessing || archiveState === 'archive_pending' ? (
                <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 10 }}>
                  <RefreshCw size={18} className="spin" style={{ color: 'var(--primary)' }} />
                  <p style={{ margin: 0, fontWeight: 600, color: 'var(--text)' }}>
                    {archiveProcessing ? '后台正在同步邮件正文…' : '正文同步任务已排队'}
                  </p>
                  <p style={{ margin: 0, fontSize: 12 }}>后台归档 Worker 将拉取并保存完整原文。</p>
                </div>
              ) : isPendingArchive ? (
                <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
                  <p style={{ margin: '0 0 8px 0', fontWeight: 600 }}>邮件正文尚未完成同步</p>
                  <p style={{ margin: '0 0 12px 0', fontSize: 12 }}>该邮件目前仅同步了元数据摘要。后台归档任务将自动排队拉取完整原文。</p>
                  <button
                    type="button"
                    onClick={handleSyncBody}
                    style={{
                      padding: '4px 12px',
                      borderRadius: 6,
                      border: '1px solid var(--line)',
                      background: 'var(--surface)',
                      color: 'var(--text)',
                      cursor: 'pointer',
                      fontSize: 12,
                    }}
                  >
                    立即拉取正文
                  </button>
                </div>
              ) : (
                <p style={{ margin: 0, fontWeight: 600 }}>邮件正文尚未完成同步</p>
              )}
            </div>
          ) : html ? (
            <>
              {/* A277: judge remote images on the SANITIZED html, not the raw
                  body — markup that sanitization strips (e.g. inside a
                  script) must not trigger the banner, and an unquoted
                  src= must still be recognised. */}
              {!loadRemoteImages && preparedMailHtml && hasRemoteImages(preparedMailHtml.sanitizedHtml) && (
                <div data-ui="MR12" className="remote-image-notice" role="status">
                  <span className="remote-image-notice-label">远程图片已拦截</span>
                  <button
                    type="button"
                    className="remote-image-info"
                    title="为保护隐私（防追踪），远程图片默认不加载；它们可能包含追踪像素。"
                    aria-label="查看远程图片拦截说明"
                  >?</button>
                  <span data-ui="MR13" className="remote-image-split">
                    <button
                      type="button"
                      className="remote-image-main"
                      disabled={allowingImages}
                      onClick={handleAllowMessageImages}
                    >加载图片</button>
                    {canAllowSender && (
                      <>
                        <button
                          ref={imageMenuTriggerRef}
                          type="button"
                          className="remote-image-arrow"
                          aria-label="更多图片选项"
                          aria-haspopup="menu"
                          aria-expanded={imageMenuOpen}
                          disabled={allowingImages}
                          onClick={openImageMenu}
                        >▾</button>
                        {imageMenuOpen && (
                          <div className="remote-image-menu" role="menu" ref={imageMenuRef}>
                            <button
                              type="button"
                              role="menuitem"
                              disabled={allowingImages}
                              onClick={() => {
                                setImageMenuOpen(false)
                                imageMenuTriggerRef.current?.focus()
                                void handleAllowSenderImages()
                              }}
                            >始终加载此发件人的图片</button>
                          </div>
                        )}
                      </>
                    )}
                  </span>
                  {allowImagesError && (
                    <span className="remote-image-error" role="alert">{allowImagesError}</span>
                  )}
                </div>
              )}
              {resolvedTheme === 'dark' && mailThemeClass === 'light' && !isDarkInverted ? (
                <div
                  className="mail-paper-card"
                  style={{
                    background: '#FFFFFF',
                    borderRadius: 8,
                    padding: '16px',
                    boxSizing: 'border-box',
                    boxShadow: '0 4px 16px rgba(0, 0, 0, 0.28)',
                    flex: 1,
                    display: 'flex',
                    flexDirection: 'column',
                    minHeight: 'calc(100vh - 240px)',
                  }}
                >
                  <iframe
                    key={`${currentMailKey}-${resolvedTheme}-original-${loadRemoteImages ? 'remote' : 'blocked'}`}
                    className="email-body email-body-frame"
                    title="邮件正文"
                    sandbox={MAIL_IFRAME_SANDBOX}
                    referrerPolicy="no-referrer"
                    srcDoc={mailSrcdoc}
                    style={{ width: '100%', flex: 1, minHeight: 'calc(100vh - 272px)', border: 0, background: '#FFFFFF', borderRadius: 6, display: 'block' }}
                  />
                </div>
              ) : (
                <iframe
                  key={`${currentMailKey}-${resolvedTheme}-${isDarkInverted ? 'inverted' : 'normal'}-${loadRemoteImages ? 'remote' : 'blocked'}`}
                  className="email-body email-body-frame"
                  title="邮件正文"
                  sandbox={MAIL_IFRAME_SANDBOX}
                  referrerPolicy="no-referrer"
                  srcDoc={mailSrcdoc}
                  style={{
                    width: '100%',
                    flex: 1,
                    minHeight: 'calc(100vh - 240px)',
                    border: 0,
                    background: resolvedTheme === 'dark' ? '#222729' : '#FFFFFF',
                    borderRadius: 8,
                    display: 'block',
                  }}
                />
              )}
            </>
            ) : displayBody ? (
              <div className="email-body email-body-text" style={{ flex: 1, minHeight: 'calc(100vh - 240px)' }}>{displayBody}</div>
            ) : null}
            </>
          )}
          {(detail?.attachments || []).length > 0 && (
            <div data-ui="MR09" className="attachment-list" style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 18 }}>
              {detail!.attachments!.map((att, i) => {
                const href = att.id ? mailCoreAttachmentUrl(att.id) : undefined
                return (
                  <a
                    key={att.id || i}
                    href={href}
                    download={att.name || true}
                    target="_blank"
                    rel="noopener noreferrer"
                    style={{ padding: '10px 12px', border: '1px solid var(--line)', borderRadius: 9, color: 'inherit', textDecoration: 'none' }}
                  >
                    <strong>{att.name || '附件'}</strong>
                    {att.size ? <small style={{ display: 'block', color: 'var(--muted)' }}>{formatFileSize(att.size)}</small> : null}
                  </a>
                )
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  )
})

export default MessageReader
