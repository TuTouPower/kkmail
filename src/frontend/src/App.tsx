import { CodeFolder } from './components/verification_codes'
import { OutboxList, OutboxReader } from './components/local_outbox'
import { MailTarget } from './components/message_tools'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, MotionConfig, motion } from 'motion/react'
import { clearLocalAccountFilter, useMailStore } from './store/mailStore'
import MessageList from './components/MessageList'
import LoginPage from './components/LoginPage'
import ColumnResize from './components/ColumnResize'
import ErrorBoundary from './components/ErrorBoundary'
import { UNAUTHORIZED_EVENT, api } from './api/client'
import { fetchAccounts, queryClient, queryKeys } from './api/queries'
import './design-system/tokens.css'
import './design-system/base.css'
import './design-system/components.css'
import './design-system/motion-surfaces.css'
import { EASE_OUT_QUINT, IS_TEST_ENV } from './design-system/motionTokens'
import { useIsWide } from './lib/viewport'
import { workspaceGridColumns } from './lib/workspaceLayout'
import { useMailCoreRealtime } from './hooks/useMailCoreRealtime'
import { resolveTheme } from './lib/theme'
import { PreferenceSyncNotice } from './components/preference_sync_notice'
import { startPreferencesSync, stopPreferencesSync } from './store/preferencesSync'

const Composer = lazy(() => import('./components/composer'))
const Sidebar = lazy(() => import('./components/Sidebar'))
const MessageReader = lazy(() => import('./components/MessageReader'))
const SettingsPage = lazy(() => import('./components/SettingsModal'))
const UiReferenceOverlay = lazy(() => import('./components/UiReferenceOverlay'))

function resetSessionState() {
  queryClient.removeQueries({ queryKey: queryKeys.verificationCodes })
  queryClient.removeQueries({ queryKey: queryKeys.outgoing })
  useMailStore.getState().setView({ type: 'allInbox' })
}

function App() {
  const codesOpen = useMailStore(s => s.codesOpen)
  const outboxOpen = useMailStore(s => s.outboxOpen)
  const composePanel = useMailStore(s => s.composePanel)
  const theme = useMailStore((s) => s.theme)
  const mobileView = useMailStore((s) => s.mobileView)
  const sidebarCollapsed = useMailStore((s) => s.sidebarCollapsed)
  const mobileSidebarOpen = useMailStore((s) => s.mobileSidebarOpen)
  const closeMobileSidebar = useMailStore((s) => s.closeMobileSidebar)
  const settingsOpen = useMailStore((s) => s.settingsOpen)
  const view = useMailStore((s) => s.view)
  const selectedKey = useMailStore((s) => s.selectedKey)
  const listFilter = useMailStore((s) => s.listFilter)
  const sidebarWidth = useMailStore((s) => s.sidebarWidth)
  const listWidth = useMailStore((s) => s.listWidth)
  const setSidebarWidth = useMailStore((s) => s.setSidebarWidth)
  const setListWidth = useMailStore((s) => s.setListWidth)
  const uiReferenceEnabled = useMailStore((s) => s.uiReferenceEnabled ?? true)
  const [authed, setAuthed] = useState<boolean | null>(null)
  const [sessionCheckFailed, setSessionCheckFailed] = useState(false)
  const [sessionCheckAttempt, setSessionCheckAttempt] = useState(0)
  const [oauthReturnPending, setOAuthReturnPending] = useState(false)
  const consumeOAuthReturn = useCallback(() => setOAuthReturnPending(false), [])

  useMailCoreRealtime(authed === true)
  const accountsQuery = useQuery({
    queryKey: queryKeys.accounts,
    queryFn: fetchAccounts,
    enabled: authed === true,
  })

  useEffect(() => {
    if (!accountsQuery.isSuccess) return
    const enabledIds = new Set(
      accountsQuery.data.filter((account) => account.sync_enabled !== false).map((account) => account.id),
    )
    const state = useMailStore.getState()
    const filterId = state.outboxOpen && state.outboxAccountId
      ? state.outboxAccountId
      : state.codesOpen && state.codesAccountId
        ? state.codesAccountId
        : undefined
    const staleKeys = queryClient.getQueryCache().getAll().flatMap((query) => {
      const key = query.queryKey
      if (key[0] === 'outgoing' && key[1] === 'account' && typeof key[2] === 'string' && !enabledIds.has(key[2])) {
        return [key]
      }
      if (key[0] === 'mail-core' && key[1] === 'verification-codes' && key[2] === 'account'
        && typeof key[3] === 'string' && !enabledIds.has(key[3])) {
        return [key]
      }
      return []
    })
    for (const key of staleKeys) queryClient.removeQueries({ queryKey: key })
    if (filterId && !enabledIds.has(filterId)) clearLocalAccountFilter(filterId)
  }, [accountsQuery.isSuccess, accountsQuery.data])

  useEffect(() => {
    if (authed !== true) {
      stopPreferencesSync()
      return
    }
    const controller = new AbortController()
    void startPreferencesSync(controller.signal)
    return () => {
      controller.abort()
      stopPreferencesSync()
    }
  }, [authed])

  useEffect(() => {
    const apply = () => {
      document.documentElement.dataset.theme = resolveTheme(theme)
    }
    apply()
    if (theme !== 'system') return
    if (typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => apply()
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [theme])

  const wide = useIsWide()
  const drawerOpen = mobileSidebarOpen && !wide
  const sidebarToggleRef = useRef<HTMLButtonElement | null>(null)
  const drawerWasOpen = useRef(false)

  useEffect(() => {
    if (drawerWasOpen.current && !drawerOpen) {
      requestAnimationFrame(() => {
        const toggle = sidebarToggleRef.current
        if (toggle?.isConnected && toggle.getClientRects().length) toggle.focus()
      })
    }
    drawerWasOpen.current = drawerOpen
  }, [drawerOpen])

  const appRef = useRef<HTMLDivElement>(null)
  const workspaceRef = useRef<HTMLDivElement>(null)
  const dragSidebarRef = useRef(sidebarWidth)
  const dragListRef = useRef(listWidth)

  useEffect(() => {
    dragSidebarRef.current = sidebarWidth
  }, [sidebarWidth])

  useEffect(() => {
    dragListRef.current = listWidth
  }, [listWidth])

  useEffect(() => {
    if (!drawerOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeMobileSidebar()
    }
    window.addEventListener('keydown', onKey)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = prevOverflow
    }
  }, [drawerOpen, closeMobileSidebar])

  useEffect(() => {
    if (wide && mobileSidebarOpen) closeMobileSidebar()
  }, [wide, mobileSidebarOpen, closeMobileSidebar])

  function consumeOAuthReturnIfPresent(): boolean {
    if (typeof window === 'undefined' || window.location.hash !== '#oauth-return') return false
    useMailStore.getState().openSettings()
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`)
    return true
  }

  useEffect(() => {
    let cancelled = false
    api
      .checkSession()
      .then((ok) => {
        if (!cancelled) {
          setSessionCheckFailed(false)
          setAuthed(ok)
          if (ok && consumeOAuthReturnIfPresent()) {
            setOAuthReturnPending(true)
          }
        }
      })
      .catch(() => {
        if (!cancelled) setSessionCheckFailed(true)
      })
    const onUnauthorized = () => {
      setSessionCheckFailed(false)
      resetSessionState()
      setAuthed(false)
    }
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => {
      cancelled = true
      window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    }
  }, [sessionCheckAttempt])

  if (authed === null) {
    return (
      <MotionConfig reducedMotion="user">
        <div className="session-gate-screen">
          <div className="session-gate-card">
            {sessionCheckFailed ? (
              <>
                <div role="alert">无法连接 mail-core，暂时无法检查登录状态。</div>
                <button
                  type="button"
                  className="session-retry-btn"
                  data-testid="retry-session-check"
                  onClick={() => {
                    setSessionCheckFailed(false)
                    setSessionCheckAttempt((attempt) => attempt + 1)
                  }}
                >
                  重试
                </button>
              </>
            ) : (
              <div>正在检查登录状态…</div>
            )}
          </div>
        </div>
      </MotionConfig>
    )
  }

  if (!authed) {
    return (
      <MotionConfig reducedMotion="user">
        <LoginPage
          onSuccess={() => {
            resetSessionState()
            setAuthed(true)
            if (consumeOAuthReturnIfPresent()) {
              setOAuthReturnPending(true)
            }
            void queryClient.invalidateQueries()
          }}
        />
        {uiReferenceEnabled && (
          <Suspense fallback={null}>
            <UiReferenceOverlay />
          </Suspense>
        )}
      </MotionConfig>
    )
  }

  const gridColumns = workspaceGridColumns({ wide, sidebarCollapsed, settingsOpen, sidebarWidth, listWidth })
  const viewResetKey = JSON.stringify(view)
  const listResetKey = JSON.stringify([view, listFilter, selectedKey])
  const readerResetKey = JSON.stringify([view, selectedKey])

  return (
    <MotionConfig reducedMotion="user">
      <MailTarget />
      <PreferenceSyncNotice />
      <div
        ref={appRef}
        className={['app', drawerOpen ? 'sidebar-open' : '']
          .filter(Boolean)
          .join(' ')}
        data-mobile-view={mobileView}
        style={{ ['--sidebar-w' as string]: `${sidebarWidth}px`, ['--list-w' as string]: `${listWidth}px` }}
      >
        <div
          ref={workspaceRef}
          className="workspace"
          data-testid="mail-workspace"
          style={gridColumns ? { gridTemplateColumns: gridColumns } : undefined}
        >
          {(!wide || !sidebarCollapsed) && (
            <ErrorBoundary inline fallbackTitle="侧栏加载失败" resetKey={viewResetKey}>
              <Suspense fallback={null}>
                <Sidebar />
              </Suspense>
            </ErrorBoundary>
          )}
          {wide && !sidebarCollapsed && (
            <ColumnResize
              ariaLabel="调整侧栏宽度"
              value={sidebarWidth}
              min={180}
              max={420}
              onDrag={(dx) => {
                const next = Math.min(420, Math.max(180, Math.round(dragSidebarRef.current + dx)))
                dragSidebarRef.current = next
                if (appRef.current) {
                  appRef.current.style.setProperty('--sidebar-w', `${next}px`)
                }
                if (workspaceRef.current) {
                  workspaceRef.current.style.gridTemplateColumns =
                    workspaceGridColumns({
                      wide,
                      sidebarCollapsed,
                      settingsOpen,
                      sidebarWidth: next,
                      listWidth: dragListRef.current,
                    }) ?? ''
                }
              }}
              onDragEnd={() => {
                setSidebarWidth(dragSidebarRef.current)
              }}
            />
          )}
          {settingsOpen ? (
            <ErrorBoundary inline fallbackTitle="设置加载失败">
              <Suspense fallback={<div role="status">正在加载设置…</div>}>
                <SettingsPage
                  sidebarToggleRef={sidebarToggleRef}
                  oauthReturn={oauthReturnPending}
                  onOAuthReturnConsumed={consumeOAuthReturn}
                />
              </Suspense>
            </ErrorBoundary>
          ) : (
            <>
              <ErrorBoundary inline fallbackTitle="邮件列表加载失败" resetKey={listResetKey}>
                {codesOpen && <CodeFolder active={codesOpen} sidebarToggleRef={sidebarToggleRef}/>}
                {!codesOpen && (outboxOpen ? <OutboxList sidebarToggleRef={sidebarToggleRef} /> : <MessageList sidebarToggleRef={sidebarToggleRef} />)}
              </ErrorBoundary>
              {wide && (
                <ColumnResize
                  ariaLabel="调整邮件列表宽度"
                  value={listWidth}
                  min={260}
                  max={560}
                  onDrag={(dx) => {
                    const next = Math.min(560, Math.max(260, Math.round(dragListRef.current + dx)))
                    dragListRef.current = next
                    if (appRef.current) {
                      appRef.current.style.setProperty('--list-w', `${next}px`)
                    }
                    if (workspaceRef.current) {
                      workspaceRef.current.style.gridTemplateColumns =
                        workspaceGridColumns({
                          wide,
                          sidebarCollapsed,
                          settingsOpen,
                          sidebarWidth: dragSidebarRef.current,
                          listWidth: next,
                        }) ?? ''
                    }
                  }}
                  onDragEnd={() => {
                    setListWidth(dragListRef.current)
                  }}
                />
              )}
              <ErrorBoundary inline fallbackTitle="邮件详情加载失败" resetKey={readerResetKey}>
                <Suspense fallback={null}>
                  {outboxOpen ? <OutboxReader /> : <MessageReader />}
                </Suspense>
              </ErrorBoundary>
            </>
          )}
        </div>
        {IS_TEST_ENV ? (
          drawerOpen && (
            <div
              className="drawer-backdrop"
              data-testid="drawer-backdrop"
              aria-hidden="true"
              onClick={(e) => {
                e.preventDefault()
                e.stopPropagation()
                closeMobileSidebar()
              }}
            />
          )
        ) : (
          <AnimatePresence>
            {drawerOpen && (
              <motion.div
                key="drawer-backdrop"
                className="drawer-backdrop"
                data-testid="drawer-backdrop"
                aria-hidden="true"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1, transition: { duration: 0.18, ease: EASE_OUT_QUINT } }}
                exit={{ opacity: 0, transition: { duration: 0.14, ease: EASE_OUT_QUINT } }}
                onClick={(e) => {
                  e.preventDefault()
                  e.stopPropagation()
                  closeMobileSidebar()
                }}
              />
            )}
          </AnimatePresence>
        )}
        {composePanel && <Suspense fallback={null}><Composer /></Suspense>}
        {uiReferenceEnabled && (
          <Suspense fallback={null}>
            <UiReferenceOverlay />
          </Suspense>
        )}
      </div>
    </MotionConfig>
  )
}

export default App
