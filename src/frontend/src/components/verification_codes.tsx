import type { schemas } from '../api/schemaTypes'
import { Copy, PanelLeft, RefreshCw } from 'lucide-react'
import { useIsWide } from '../lib/viewport'
import { ComposeButton } from './compose_button'
import { useEffect, useRef, useState, type Ref } from 'react'
import { useInfiniteQuery } from '@tanstack/react-query'
import { apiRequest } from '../api/client'
import { queryKeys } from '../api/queries'
import { mailCoreToMailItem, type MailCoreMessage } from '../api/mailCore'
import { copyTextToClipboard } from '../lib/clipboard'
import { useMailStore } from '../store/mailStore'

export const VERIFICATION_CODES_QUERY_KEY = queryKeys.verificationCodes

export function CodeButtons({ codes }: { codes?: string[] }) {
  const hidden = useMailStore(s => s.hideCodes)
  const [feedback, setFeedback] = useState('')
  if (!codes?.length) return null
  async function copy(code: string) {
    try { await copyTextToClipboard(code); setFeedback('已复制') }
    catch { setFeedback('复制失败') }
  }
  return <span style={{ display: 'inline-flex', maxWidth: '100%', alignItems: 'center', overflowX: 'auto', gap: 3 }}>
    {codes.map((code, index) => <button key={index} className="sort-btn" type="button"
      onKeyDown={e => e.stopPropagation()}
      onClick={e => { e.stopPropagation(); void copy(code) }}
      aria-label={'复制验证码 ' + (index + 1)}>{hidden ? '复制码' + (codes.length > 1 ? index + 1 : '') : code}</button>)}
    {feedback && <span role="status">{feedback}</span>}
  </span>
}

function CodeCandidate({ code, index, total, hidden }: { code: string; index: number; total: number; hidden: boolean }) {
  const [feedback, setFeedback] = useState('')
  const timer = useRef<number | null>(null)
  useEffect(() => () => {
    if (timer.current !== null) window.clearTimeout(timer.current)
  }, [])
  async function copy() {
    let message = '已复制'
    try { await copyTextToClipboard(code) } catch { message = '复制失败' }
    setFeedback(message)
    if (timer.current !== null) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setFeedback(''), 2000)
  }
  const label = '复制验证码 ' + (index + 1)
  return <span className="code-candidate">
    <button type="button" className={hidden ? 'code-copy-btn' : 'code-value-btn'} aria-label={label}
      onKeyDown={e => e.stopPropagation()}
      onClick={e => { e.stopPropagation(); void copy() }}>
      {hidden ? <>
        <Copy size={14} aria-hidden="true" />
        <span>复制码{total > 1 ? index + 1 : ''}</span>
      </> : <>
        <span className="code-digits">{code}</span>
        <Copy size={16} aria-hidden="true" />
      </>}
    </button>
    {feedback && <span className="code-feedback" role="status">{feedback}</span>}
  </span>
}

export function CodeFolder({ active = true, sidebarToggleRef }: { active?: boolean; sidebarToggleRef?: Ref<HTMLButtonElement> }) {
  const hidden = useMailStore(s => s.hideCodes)
  const selected = useMailStore(s => s.selectedKey)
  const accountId = useMailStore(s => s.codesAccountId)
  const wide = useIsWide()
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const interval = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(interval)
  }, [])
  const [error, setError] = useState('')
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [active])
  const queryKey = accountId
    ? queryKeys.verificationCodesAccount(accountId)
    : VERIFICATION_CODES_QUERY_KEY
  const records = useInfiniteQuery({
    queryKey,
    enabled: active,
    initialPageParam: '',
    queryFn: async ({ pageParam, signal }) => {
      const params = new URLSearchParams()
      if (accountId) params.set('account_id', accountId)
      if (pageParam) params.set('cursor', pageParam)
      const suffix = params.size ? '?' + params.toString() : ''
      const page = await apiRequest<schemas['CodePageOut']>(
        '/api/mail/verification-codes' + suffix, { signal })
      signal.throwIfAborted()
      return page
    },
    getNextPageParam: page => page.next_cursor ?? undefined,
    refetchInterval: query => !query.state.error && query.state.data?.pages[0]?.indexing ? 500 : false,
    gcTime: Infinity, staleTime: 0, retry: false,
  })
  const rows = records.data?.pages.flatMap(page => page.items) ?? []
  const indexing = records.data?.pages[0]?.indexing
  async function open(id: string) {
    pending.current?.abort()
    const request = new AbortController()
    pending.current = request
    setError('')
    try {
      const m = await apiRequest<MailCoreMessage>('/api/mail/messages/' + encodeURIComponent(id) + '/locate', { signal: request.signal })
      if (request.signal.aborted) return
      if (m.id !== id) throw new Error()
      useMailStore.setState({ linkedMail: mailCoreToMailItem(m), selectedKey: id, mobileView: 'detail' })
    } catch {
      if (!request.signal.aborted) setError('原信不可用，请刷新验证码列表')
    }
  }
  const store = useMailStore.getState()
  return <section className="list-pane" style={active ? undefined : {display: 'none'}} aria-label="验证码列表">
    <div className="list-header">
      <div className="list-title-row">
        <button ref={active ? sidebarToggleRef : undefined} className="list-primary-btn" aria-label="打开导航"
          onClick={wide ? store.toggleSidebar : store.toggleMobileSidebar}><PanelLeft size={16}/></button>
        <strong>验证码</strong>
        <div className="list-primary-actions">
          <label className="code-hidden-toggle"><input type="checkbox" checked={hidden} onChange={() => useMailStore.getState().setHideCodes(!hidden)}/>隐藏验证码</label>
          <ComposeButton/>
          <button className="list-primary-btn" aria-label="刷新验证码" disabled={records.isFetching}
            onClick={() => { setError(''); void records.refetch() }}><RefreshCw size={16}/></button>
        </div>
      </div>
    </div>
    <div className="message-list">
      {error && <p role="alert">{error}</p>}
      {records.isError ? <p role="alert">验证码读取失败 <button onClick={() => void (records.isFetchNextPageError
        ? records.fetchNextPage() : records.refetch())}>重试</button></p> :
        records.isPending ? <p role="status">正在读取验证码…</p> :
        indexing ? <p role="status">正在整理历史邮件…</p> : !rows.length && <p>暂无验证码</p>}
      {rows.map(m => {
        const expires = m.verification?.expires_at
        const codes = m.verification?.codes ?? []
        return <article key={m.id} className={'code-record apple-card' + (selected === m.id ? ' selected' : '')}>
          {codes.length > 0 && <div className="code-candidates">
            {codes.map((code, index) => <CodeCandidate key={index} code={code} index={index} total={codes.length} hidden={hidden} />)}
          </div>}
          <button className="code-origin" aria-label={'打开原信 ' + m.from_address} onClick={() => void open(m.id)}>
            <strong>{m.from_address}</strong>
            <span>{m.verification?.recipient || m.account_email}</span>
            <small>{m.sort_time && new Date(m.sort_time).toLocaleString()}
              {expires && (Date.parse(expires) <= now ? ' · 已过期' : ' · 预计过期 ' + new Date(expires).toLocaleString())}</small>
          </button>
        </article>
      })}
      {records.hasNextPage && !indexing && <button disabled={records.isFetching}
        onClick={() => void records.fetchNextPage()}>加载更早验证码</button>}
    </div>
  </section>
}
