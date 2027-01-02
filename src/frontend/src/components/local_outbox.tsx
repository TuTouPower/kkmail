import { useEffect, useRef, useState, type Ref } from 'react'
import { type InfiniteData, useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, PanelLeft, RefreshCw } from 'lucide-react'
import { apiRequest } from '../api/client'
import { queryKeys } from '../api/queries'
import { addresses, type Outgoing, type OutgoingDetail } from '../lib/composer'
import { errorMessage } from '../lib/actions'
import { useMailStore } from '../store/mailStore'
import { useIsWide } from '../lib/viewport'
import { ComposeButton } from './compose_button'

const states = { draft: '待发送', waiting: '等待发送', sending: '发送中', accepted: '服务商已受理', partial: '部分拒收', rejected: '发送失败', unknown: '结果待核实，请检查已发送' }
const base = '/api/outgoing'
function outboxKey(accountId?: string) {
  return accountId ? queryKeys.outgoingAccount(accountId) : queryKeys.outgoing
}

function Undo({ row, action }: { row: Outgoing; action: () => void }) {
  const deadline = Date.parse(row.due_at ?? '')
  const [expired, setExpired] = useState(() => !(deadline > Date.now()))
  useEffect(() => {
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, deadline - Date.now()))
    return () => window.clearTimeout(timer)
  }, [deadline])
  return expired ? <span>已结束撤销窗口</span> : <button onClick={() => {
    if (Date.now() < deadline) action()
    else setExpired(true)
  }}>撤销发送</button>
}

class RangeChanged extends Error {}

type Page = { rows: Outgoing[]; next?: Outgoing }
type Cursor = { after: Outgoing; expected: Outgoing; index: number; selected?: string } | null
const size = 50

// Compare instants to microsecond precision. Send the original timestamp back unchanged.
function orderKey(row: Outgoing) {
  const fraction = row.updated_at.match(/\.(\d+)/)?.[1] ?? ''
  return new Date(row.updated_at).toISOString().slice(0, 19) + fraction.padEnd(6, '0') + row.id
}

// A non-boundary row may move to a page already read. Never commit a
// multi-request refresh that loses a selection still visible on the server.
async function verifySelection(cursor: Cursor, rows: Outgoing[], signal: AbortSignal) {
  const id = useMailStore.getState().outgoingId
  if (!id || cursor?.selected === id || rows.some(row => row.id === id)) return
  try {
    const current = await apiRequest<Outgoing>(base + '/' + id, { signal })
    if (current.state !== 'accepted') throw new RangeChanged()
  } catch (e) {
    if ((e as {status?:number}).status !== 404) throw e
  }
}

async function readPage(
  cursor: Cursor,
  signal: AbortSignal,
  previous?: InfiniteData<Page>,
  accountId?: string,
): Promise<Page> {
  const end = previous?.pages.at(-1)
  const boundary = end?.rows.at(-1)
  const refreshingTail = previous && (cursor?.index ?? 0) === previous.pages.length - 1
  const rows: Outgoing[] = []
  let after = cursor?.after
  let expected = cursor?.expected
  for (;;) {
    const params = new URLSearchParams({ limit: String(size + 1), visible_only: 'true' })
    if (accountId) params.set('account_id', accountId)
    if (after) {
      params.set('before_updated_at', after.updated_at)
      params.set('before_id', after.id)
    }
    const batch = await apiRequest<Outgoing[]>(base + '?' + params, { signal })
    signal.throwIfAborted()
    // Discard a torn refresh before it can close a visible selection.
    if (expected && (!batch[0] || orderKey(batch[0]) !== orderKey(expected) ||
      batch[0].revision !== expected.revision)) throw new RangeChanged()
    rows.push(...batch.slice(0, size))
    if (batch.length <= size) {
      if (cursor || after) await verifySelection(cursor, rows, signal)
      return { rows }
    }
    const last = batch[size - 1]
    if (!refreshingTail || !boundary || (end?.next && orderKey(last) <= orderKey(boundary))) {
      if (refreshingTail && (cursor || after)) await verifySelection(cursor, rows, signal)
      return { rows, next: batch[size] }
    }
    // New arrivals can push an already loaded item past the last page.
    if (after && orderKey(last) >= orderKey(after)) throw new Error('分页游标未前进')
    expected = batch[size]
    after = last
  }
}

function useOutbox(poll = false, accountId?: string) {
  const client = useQueryClient()
  const queryKey = outboxKey(accountId)
  const result = useInfiniteQuery({
    queryKey,
    initialPageParam: null as Cursor,
    queryFn: ({ pageParam, signal }) => readPage(pageParam, signal, client.getQueryData<InfiniteData<Page>>(queryKey), accountId),
    getNextPageParam: (page, pages) => {
      if (!page.next) return undefined
      const id = useMailStore.getState().outgoingId
      return {
        expected: page.next, after: page.rows[page.rows.length - 1], index: pages.length,
        selected: id && pages.some(p => p.rows.some(row => row.id === id)) ? id : undefined,
      }
    },
    refetchInterval: poll ? 2500 : false,
    retry: false,
  })
  const retrying = useRef(false)
  const { error, refetch, isSuccess } = result
  useEffect(() => {
    if (isSuccess) retrying.current = false
    if (poll && error instanceof RangeChanged && !retrying.current) {
      retrying.current = true
      void refetch()
    }
  }, [poll, error, isSuccess, refetch])
  const unique = new Map<string, Outgoing>()
  for (const page of result.data?.pages ?? []) {
    for (const row of page.rows) {
      const prior = unique.get(row.id)
      if (!prior || prior.revision < row.revision) unique.set(row.id, row)
    }
  }
  return { ...result, rows: [...unique.values()] }
}

function back() {
  useMailStore.setState({ outgoingId: undefined, mobileView: 'list' })
}

export function OutboxList({ sidebarToggleRef }: {sidebarToggleRef?: Ref<HTMLButtonElement>}) {
  const wide = useIsWide()
  const id = useMailStore(s => s.outgoingId)
  const accountId = useMailStore(s => s.outboxAccountId)
  const { rows, isError, isPending, hasNextPage, isFetching, fetchNextPage, refetch } = useOutbox(true, accountId)
  const store = useMailStore.getState()
  return <section className="list-pane" aria-label="本地发件箱列表">
    <div className="list-header"><div className="list-title-row">
      <button className="list-primary-btn" aria-label="打开导航" ref={sidebarToggleRef}
        onClick={wide ? store.toggleSidebar : store.toggleMobileSidebar}><PanelLeft size={16}/></button>
      <strong>本地发件箱</strong>
      <div className="list-primary-actions"><ComposeButton/>
        <button className="list-primary-btn" aria-label="刷新本地发件箱" onClick={()=>void refetch()}><RefreshCw size={16}/></button>
      </div>
    </div></div>
    <div className="message-list">
      {isError ? <p role="alert">加载失败，请刷新</p> : !rows.length && (isPending ? '加载中' : '暂无邮件')}
      {rows.map(row => <button key={row.id} className={'message-row apple-card' + (id === row.id ? ' selected' : '')}
        style={{width:'100%', display:'block', textAlign:'left', overflowWrap:'anywhere'}}
        onClick={()=>useMailStore.setState({outgoingId:row.id,mobileView:'detail'})}>
        <strong>{row.subject || '无主题'}</strong><div>{row.sender} · {states[row.state]}</div>
        <small>{new Date(row.updated_at).toLocaleString()}</small>
      </button>)}
      {hasNextPage && <button disabled={isFetching} onClick={()=>void fetchNextPage()}>加载更早邮件</button>}
    </div>
  </section>
}

export function OutboxReader() {
  const id = useMailStore(s=>s.outgoingId)
  const accountId = useMailStore(s=>s.outboxAccountId)
  const { rows, isSuccess, isFetching } = useOutbox(false, accountId)
  const row = rows.find(r=>r.id===id)
  useEffect(()=>{
    if (id && !row && isSuccess && !isFetching && useMailStore.getState().outgoingId === id) back()
  },[id,row,isSuccess,isFetching])
  return <section className="reader-pane" aria-label="本地发件详情"><div className="reader-scroll">
    {row ? <OutboxDetail key={row.id} row={row}/> : '未选择邮件'}
  </div></section>
}

function OutboxDetail({ row }: {row: Outgoing}) {
  const query = useQueryClient()
  const accountId = useMailStore(s => s.outboxAccountId)
  const cacheKey = outboxKey(accountId)
  const [notice,setNotice] = useState('')
  const [busy,setBusy] = useState(false)
  const url = base + '/' + row.id
  const detail = useQuery({
    queryKey: ['outgoing-detail',row.id,row.revision,row.state],
    queryFn: ({signal})=>apiRequest<OutgoingDetail>(url,{signal}),
    enabled: !row.history,
    retry:false,
  })
  const history = row.history || detail.data?.history
  const draft = detail.data && !detail.data.history ? detail.data.draft : undefined
  async function act(action: 'delete' | 'undo' | 'edit') {
    if (history || busy || (action==='delete' && !window.confirm('删除这封待发送邮件？'))) return
    setBusy(true)
    setNotice('')
    try {
      if (action !== 'edit') {
        const updated = await apiRequest<Outgoing | true>(url + (action==='undo'?'/undo':'') + '?revision=' + row.revision,
          {method:action==='undo'?'POST':'DELETE'})
        if (action === 'delete' && useMailStore.getState().outgoingId === row.id) back()
        await query.cancelQueries({queryKey: queryKeys.outgoing})
        const keys = accountId ? [queryKeys.outgoing, cacheKey] : [queryKeys.outgoing]
        for (const key of keys) {
          query.setQueryData<InfiniteData<Page>>(key, old => old && ({
            ...old,
            pages: old.pages.map(page => ({
              ...page,
              rows: page.rows.flatMap(item => {
                if (item.id !== row.id) return [item]
                if (updated === true) return []
                return [item.revision > updated.revision ? item : updated]
              }),
            })),
          }))
        }
        await query.invalidateQueries({queryKey: queryKeys.outgoing})
        return
      }
      if (!draft || detail.data?.revision !== row.revision || detail.data.state !== row.state) throw new Error('请刷新后重试')
      if (useMailStore.getState().composePanel) throw new Error('请先关闭当前写信窗口')
      const copy = {...draft, files: draft.files ?? []}
      let revision = row.revision
      if (row.state !== 'draft') {
        if (row.state === 'partial') {
          for (const key of ['to','cc','bcc'] as const) {
            copy[key] = addresses(copy[key]).filter(a => row.refused.includes(a.match(/<([^<>]+)>/)?.[1] ?? a)).join(', ')
          }
        }
        const saved = await apiRequest<Outgoing>(url + '?revision=' + revision,{method:'PUT',body:JSON.stringify(copy)})
        revision = saved.revision
        void query.invalidateQueries({queryKey: queryKeys.outgoing})
      }
      const state = useMailStore.getState()
      if (state.outgoingId === row.id && !state.composePanel) {
        useMailStore.setState({composePanel:'edit',composeSeed:{id:row.id,revision,draft:copy}})
      }
    } catch (e) { setNotice(errorMessage(e)) }
    finally { setBusy(false) }
  }
  return <article className="mail-paper-card" style={{overflowWrap:'anywhere'}}>
    <button className="reader-action mobile-only" aria-label="返回列表" onClick={back}><ArrowLeft size={16}/></button>
    <h2>{row.subject || '无主题'}</h2>
    <p>{row.sender} · {states[row.state]} · {new Date(row.submitted_at ?? row.updated_at).toLocaleString()}</p>
    {row.refused.length > 0 && <p>拒收：{row.refused.join(', ')}</p>}
    {notice && <p role="alert">{notice}</p>}
    {history && <p>历史回执</p>}
    {!history && <fieldset disabled={busy} style={{border:0,padding:0}}>
      {row.state==='waiting' && <Undo key={row.revision} row={row} action={()=>void act('undo')}/>}
      {['draft','partial','rejected'].includes(row.state) && <button disabled={!draft} onClick={()=>void act('edit')}>
        {row.state==='partial'?'编辑拒收地址':'继续编辑'}</button>}
      {row.state==='draft' && <button onClick={()=>void act('delete')}>删除</button>}
      {detail.isError && <><p role="alert">{errorMessage(detail.error, '读取详情失败')}</p>
        <button onClick={()=>void detail.refetch()}>重新读取详情</button></>}
    </fieldset>}
    {!history && draft && <DraftContent draft={draft}/>}
  </article>
}

function DraftContent({ draft }: { draft: Extract<OutgoingDetail, { history: false }>['draft'] }) {
  return <>
    <p>收件人：{draft.to}</p>
    {draft.cc && <p>抄送：{draft.cc}</p>}
    {draft.bcc && <p>密送：{draft.bcc}</p>}
    {draft.files?.map(file => <div key={file.id}>{file.name}</div>)}
    <div style={{ whiteSpace: 'pre-wrap' }}>{draft.text}</div>
  </>
}
