import { useEffect, useMemo, useRef, useState } from 'react'
import { bodyFingerprint, readTranslationCache, writeTranslationCache } from '../lib/translationCache'
import { applyTranslationsToHtml, extractVisibleTextSegments, joinPlainText, splitPlainText } from '../lib/mailTranslation'
import { prepareMailHtml } from '../lib/mailBody'
import { translateSegments, TranslationNotConfiguredError, TranslationRequestError, type TranslationEnginePreference } from '../lib/translationProvider'
import type { MailDetail } from '../api/queries'

interface TranslationViewState {
  messageId: string
  status: 'idle' | 'loading' | 'done' | 'error'
  translatedBody: string | null
  targetLang: string
  engine: 'browser' | 'server'
  error: string | null
  notConfigured: boolean
  progress: number | null
  fingerprint?: string
}

interface SettingsQueryLike {
  isPending: boolean
  isError: boolean
  refetch: () => unknown
}

export function useReaderTranslation({
  selectedId,
  selectedKey,
  detail,
  body,
  html,
  settingsQuery,
  translationEngine,
}: {
  selectedId: string | null
  selectedKey: string | null
  detail: MailDetail | undefined
  body: string
  html: boolean
  settingsQuery: SettingsQueryLike
  translationEngine: TranslationEnginePreference | null
}) {
  const translationFingerprint = useMemo(
    () => (selectedId && detail?.body ? bodyFingerprint(detail.body, detail.body_type) : null),
    [selectedId, detail],
  )
  const [translationStates, setTranslationStates] = useState<Record<string, TranslationViewState>>({})
  const [showOriginal, setShowOriginal] = useState(false)
  const translationGenerationRef = useRef(0)
  const translationAbortRef = useRef<AbortController | null>(null)
  const selectedIdRef = useRef<string | null>(null)
  useEffect(() => { selectedIdRef.current = selectedId }, [selectedId])
  const currentTranslation = selectedId ? translationStates[selectedId] : undefined
  const translationStatus = currentTranslation?.status ?? 'idle'
  const showingTranslation = currentTranslation?.status === 'done' && currentTranslation.fingerprint === translationFingerprint && !showOriginal && Boolean(currentTranslation.translatedBody)
  const displayBody = showingTranslation ? currentTranslation!.translatedBody! : body
  const preparedMailHtml = useMemo(
    () => (displayBody && html ? prepareMailHtml(displayBody, detail?.attachments, detail?.remote_images, detail?.color_scheme_hint) : null),
    [displayBody, html, detail?.attachments, detail?.remote_images, detail?.color_scheme_hint],
  )
  const hasRemoteImageContent = useMemo(
    () => Boolean(body && html && prepareMailHtml(body, detail?.attachments, undefined, detail?.color_scheme_hint).hasRemoteImages),
    [body, html, detail?.attachments, detail?.color_scheme_hint],
  )
  // oxlint-disable react/set-state-in-effect -- clear request state from the previously selected message.
  useEffect(() => {
    translationGenerationRef.current += 1
    translationAbortRef.current?.abort()
    translationAbortRef.current = null
    setTranslationStates((prev) => Object.fromEntries(Object.entries(prev).filter(([, state]) => state.status !== 'loading')))
    setShowOriginal(false)
  }, [selectedKey])
  // oxlint-enable react/set-state-in-effect
  // oxlint-disable react/set-state-in-effect -- hydrate the persisted translation for the selected message.
  useEffect(() => {
    if (!selectedId || !translationFingerprint) return
    const messageId = selectedId
    const cached = readTranslationCache(messageId, translationFingerprint)
    setTranslationStates((prev) => {
      const current = prev[messageId]
      if (current?.status === 'done' && current.fingerprint && current.fingerprint !== translationFingerprint) {
        const next = { ...prev }
        delete next[messageId]
        return next
      }
      if (!cached) return prev
      if (current && current.status !== 'idle') return prev
      return {
        ...prev,
        [messageId]: {
          messageId, status: 'done', translatedBody: cached.translatedBody, targetLang: cached.targetLang,
          engine: cached.engine, error: null, notConfigured: false, progress: null, fingerprint: translationFingerprint,
        },
      }
    })
  }, [selectedId, translationFingerprint])
  // oxlint-enable react/set-state-in-effect
  const handleTranslate = async () => {
    if (!selectedId || !detail || !body || translationStatus === 'loading') return
    const targetMsgId = selectedId
    if (translationEngine === null) {
      if (!settingsQuery.isPending) void settingsQuery.refetch()
      setTranslationStates((prev) => ({
        ...prev,
        [targetMsgId]: {
          messageId: targetMsgId, status: 'error', translatedBody: null, targetLang: '', engine: 'browser',
          error: settingsQuery.isError ? '翻译设置加载失败，请重试。' : '翻译设置加载中，请稍后重试。',
          notConfigured: false, progress: null,
        },
      }))
      return
    }
    const generation = ++translationGenerationRef.current
    translationAbortRef.current?.abort()
    const controller = new AbortController()
    translationAbortRef.current = controller
    const isCurrent = () => selectedIdRef.current === targetMsgId && translationGenerationRef.current === generation
    let segments: string[]
    try { segments = html ? extractVisibleTextSegments(preparedMailHtml?.sanitizedHtml ?? '') : splitPlainText(body).segments } catch { return }
    if (segments.length === 0) {
      setTranslationStates((prev) => ({
        ...prev,
        [targetMsgId]: {
          messageId: targetMsgId, status: 'error', translatedBody: null, targetLang: '', engine: 'browser',
          error: '正文没有可翻译的文字。', notConfigured: false, progress: null,
        },
      }))
      return
    }
    setTranslationStates((prev) => ({
      ...prev,
      [targetMsgId]: {
        messageId: targetMsgId, status: 'loading', translatedBody: null, targetLang: '', engine: 'browser',
        error: null, notConfigured: false, progress: null,
      },
    }))
    try {
      const outcome = await translateSegments(
        segments, targetMsgId, controller.signal,
        (progress) => {
          if (controller.signal.aborted || !isCurrent()) return
          const ratio = progress.total ? progress.loaded / progress.total : progress.loaded
          setTranslationStates((prev) => {
            const current = prev[targetMsgId]
            if (!current || current.status !== 'loading') return prev
            return { ...prev, [targetMsgId]: { ...current, progress: Math.max(0, Math.min(1, ratio)) } }
          })
        },
        translationEngine,
      )
      if (controller.signal.aborted || !isCurrent()) return
      const { translations, targetLang, engine } = outcome
      let translatedBody: string
      if (html) { translatedBody = applyTranslationsToHtml(preparedMailHtml!.sanitizedHtml, translations) } else { translatedBody = joinPlainText(translations, splitPlainText(body).separators) }
      if (translationFingerprint) writeTranslationCache(targetMsgId, translationFingerprint, { translatedBody, targetLang, engine })
      setTranslationStates((prev) => ({
        ...prev,
        [targetMsgId]: {
          messageId: targetMsgId, status: 'done', translatedBody, targetLang, engine, error: null,
          notConfigured: false, progress: null, fingerprint: translationFingerprint ?? undefined,
        },
      }))
      setShowOriginal(false)
    } catch (err) {
      if (controller.signal.aborted || !isCurrent()) return
      const notConfigured = err instanceof TranslationNotConfiguredError
      setTranslationStates((prev) => ({
        ...prev,
        [targetMsgId]: {
          messageId: targetMsgId, status: 'error', translatedBody: null, targetLang: '', engine: 'browser',
          error: err instanceof TranslationRequestError ? err.message : '翻译失败，请重试。',
          notConfigured, progress: null,
        },
      }))
    }
  }
  return { currentTranslation, translationStatus, showingTranslation, displayBody, preparedMailHtml, hasRemoteImageContent, showOriginal, setShowOriginal, handleTranslate }
}
