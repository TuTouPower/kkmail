import { useCallback, useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { apiRequest } from '../api/client'
import type { schemas } from '../api/schemaTypes'
import { removeImage, referencedFiles, addresses, limit, link, mergeOutgoingRows, newEditor, validateRecipients, warnings, type Draft, type Editor, type Outgoing, type OutgoingCursor, type OutgoingDetail } from '../lib/composer'
import { errorMessage } from '../lib/actions'
import { newUuid } from '../lib/account_providers'
import { selectSender } from '../lib/sender_identity'
import { useMailStore } from '../store/mailStore'
import { Select } from '../design-system/Select'
import { useIsWide } from '../lib/viewport'
import './composer.css'

const states = { draft: '本地草稿', waiting: '等待发送', sending: '发送中', accepted: '服务商已受理', partial: '部分拒收', rejected: '发送失败', unknown: '结果待核实，请检查已发送' }
const base = '/api/outgoing'
const outKey = ['outgoing']

function readFile(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.onerror = () => reject(new Error('文件读取失败'))
    reader.readAsDataURL(file)
  })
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

function OutgoingRow({ row, drafts, onLoad, onDelete, onViewSent }: {
  row: Outgoing
  drafts: boolean
  onLoad: (row: Outgoing, undo?: boolean) => void
  onDelete: (row: Outgoing) => void
  onViewSent: (row: Outgoing) => void
}) {
  return <article>
    <strong>{row.subject || '无主题'}</strong>
    <div>{row.sender} · {states[row.state]}</div>
    <small>{new Date(row.submitted_at ?? row.updated_at).toLocaleString()}</small>
    {row.refused.length > 0 && <p>拒收：{row.refused.join(', ')}</p>}
    {row.state === 'waiting' && <Undo key={row.revision} row={row} action={() => onLoad(row, true)} />}
    {!row.history && ['draft', 'partial', 'rejected'].includes(row.state) && <button onClick={() => onLoad(row)}>
      {row.refused.length ? '编辑拒收地址' : '继续编辑'}
    </button>}
    {drafts && <button onClick={() => onDelete(row)}>删除草稿</button>}
    {!drafts && row.sender_id && <button onClick={() => onViewSent(row)}>查看已发送</button>}
  </article>
}

function ComposerFiles({ files, failed, failedUploads, uploading, onRemove, onRetryUpload, onRetryFailed, onDropFailed }: {
  files: Draft['files']
  failed: { file: File; inline: boolean }[]
  failedUploads: string[]
  uploading: boolean
  onRemove: (file: Draft['files'][number]) => void
  onRetryUpload: (file: Draft['files'][number]) => void
  onRetryFailed: (index: number) => void
  onDropFailed: (index: number) => void
}) {
  return <>
    {files.map(f => <div key={f.id}>{f.name} · {f.size} B
      {failedUploads.includes(f.id) && <button disabled={uploading} onClick={() => onRetryUpload(f)}>重试上传</button>}
      <button onClick={() => onRemove(f)}>移除</button></div>)}
    {failed.map(({ file }, index) => <div key={index}>{file.name} 读取失败
      <button onClick={() => onRetryFailed(index)}>重试</button>
      <button onClick={() => onDropFailed(index)}>移除</button></div>)}
  </>
}

export default function Composer() {
  const panel = useMailStore(s => s.composePanel)
  const view = useMailStore(s => s.view)
  const chosen = useMailStore(s => s.senderId)
  const query = useQueryClient()
  const editor = useMailStore(s => s.composeSeed) ?? null
  const setEditor = (next: Editor | null) => useMailStore.setState({ composeSeed: next ?? undefined })
  const [notice, setNotice] = useState('')
  const senders = useQuery({
    queryKey: ['senders'], queryFn: () => apiRequest<schemas['SenderOut'][]>('/api/senders'),
    enabled: !!panel, retry: false,
  })
  const choices = Array.isArray(senders.data) ? senders.data.filter(s => s.available) : []
  const pageSize = panel === 'box' ? 50 : 100
  const listUrl = (cursor: OutgoingCursor) => {
    const params = new URLSearchParams({ limit: String(pageSize) })
    if (panel === 'drafts') params.set('state', 'draft')
    else params.set('exclude_draft', 'true')
    if (cursor) { params.set('before_updated_at', cursor.updated_at); params.set('before_id', cursor.id) }
    return `${base}?${params}`
  }
  const outgoing = useQuery({
    queryKey: [...outKey, panel], queryFn: () => apiRequest<Outgoing[]>(listUrl(null)),
    enabled: panel === 'box' || panel === 'drafts',
    refetchInterval: panel === 'box' ? 2500 : false,
  })
  const [list, setList] = useState<{ panel: typeof panel; head: Outgoing[] | undefined; rows: Outgoing[]; exhausted: boolean }>({
    panel, head: undefined, rows: [], exhausted: false,
  })
  let rows = list.panel === panel ? list.rows : []
  if (list.panel !== panel || list.head !== outgoing.data) {
    const head = outgoing.data
    const merged = mergeOutgoingRows(list.panel === panel ? list.rows : [], head ?? [])
    const next = { panel, head, rows: merged, exhausted: head ? head.length < pageSize : false }
    setList(next)
    rows = next.rows
  }
  const hasMore = !list.exhausted && rows.length > 0
  const loadMore = async () => {
    const last = rows[rows.length - 1]
    if (!last) return
    try {
      const page = await apiRequest<Outgoing[]>(listUrl({ updated_at: last.updated_at, id: last.id }))
      setList(prev => prev.panel === panel
        ? { ...prev, rows: mergeOutgoingRows(prev.rows, page), exhausted: page.length < pageSize } : prev)
    } catch (err) { setNotice(errorMessage(err)) }
  }
  const sender = selectSender(choices, 'accountId' in view ? view.accountId : undefined, chosen)
  const show = (composePanel: 'edit' | 'box' | 'mini' | 'drafts' | null) => {
    useMailStore.setState({ composePanel, mobileSidebarOpen: false })
    setNotice('')
  }
  const load = async (row: Outgoing, undo = false) => {
    try {
      if (undo) {
        const reverted = await apiRequest<Outgoing>(base + '/' + row.id + '/undo?revision=' + row.revision, { method: 'POST' })
        setList(prev => prev.panel === panel ? { ...prev, rows: mergeOutgoingRows(prev.rows, [reverted]) } : prev)
        await query.invalidateQueries({ queryKey: outKey })
      }
      const result = await apiRequest<OutgoingDetail>(base + '/' + row.id)
      if (!['draft', 'partial', 'rejected'].includes(result.state)) throw new Error('当前状态不可编辑')
      if (result.refused.length) {
        for (const key of ['to', 'cc', 'bcc'] as const) {
          result.draft[key] = addresses(result.draft[key]).filter(a => result.refused.includes(a.match(/<([^<>]+)>/)?.[1] ?? a)).join(', ')
        }
      }
      if (result.state !== 'draft') {
        const saved = await apiRequest<Outgoing>(base + '/' + row.id + '?revision=' + result.revision, {
          method: 'PUT', body: JSON.stringify(result.draft),
        })
        result.revision = saved.revision
        setList(prev => prev.panel === panel ? { ...prev, rows: mergeOutgoingRows(prev.rows, [saved]) } : prev)
        void query.invalidateQueries({ queryKey: outKey })
      }
      setEditor(result)
      show('edit')
    } catch (err) { setNotice(errorMessage(err)) }
  }

  if (!panel) return null
  if (panel === 'edit' || panel === 'mini') {
    return <Write key={editor?.id ?? 'new'} initial={editor} senderId={sender?.id} choices={choices}
      minimized={panel === 'mini'} minimize={() => show('mini')} restore={() => show('edit')}
      finish={sent => { setEditor(null); show(sent ? 'box' : null); void query.invalidateQueries({ queryKey: outKey }) }} />
  }
  const drafts = panel === 'drafts'
  const deleteDraft = async (row: Outgoing) => {
    if (!window.confirm('删除这份本地草稿？')) return
    try {
      await apiRequest(base + '/' + row.id + '?revision=' + row.revision, { method: 'DELETE' })
      setList(prev => prev.panel === panel ? { ...prev, rows: prev.rows.filter(item => item.id !== row.id) } : prev)
      await query.invalidateQueries({ queryKey: outKey })
    } catch (e) { setNotice(errorMessage(e)) }
  }
  const viewSent = (row: Outgoing) => {
    useMailStore.getState().setView({ type: 'favorite', category: 'sent', accountId: row.sender_id!, email: row.sender ?? undefined })
    show(null)
  }
  return <section role="dialog" aria-label={drafts ? '本地草稿' : '发件箱'} className="compose-window">
    <header><strong>{drafts ? '本地草稿' : '发件箱'}</strong><button onClick={() => show(null)}>关闭</button></header>
    <div className="compose-scroll">
      {notice && <p role="alert">{notice}</p>}
      {outgoing.isError ? '加载失败' : !rows.length && (outgoing.isPending ? '加载中' : '暂无邮件')}
      {rows.map(row => <OutgoingRow key={row.id} row={row} drafts={drafts}
        onLoad={(target, undo) => void load(target, undo)} onDelete={target => void deleteDraft(target)} onViewSent={viewSent} />)}
      {hasMore && <button onClick={() => void loadMore()}>加载更早邮件</button>}
    </div>
  </section>
}

interface WriteProps {
  initial: Editor | null
  senderId?: string
  choices: schemas['SenderOut'][]
  minimized: boolean
  minimize: () => void
  restore: () => void
  finish: (sent: boolean) => void
}

function Write({ initial, senderId, choices, minimized, minimize, restore, finish }: WriteProps) {
  const [start] = useState(() => initial ?? newEditor(senderId))
  const [draft, setDraft] = useState(start.draft)
  const [expanded, setExpanded] = useState(Boolean(draft.cc || draft.bcc))
  const [status, setStatus] = useState(initial?.revision ? '草稿已保存' : '')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reading, setReading] = useState(false)
  const [failed, setFailed] = useState<{ file: File; inline: boolean }[]>([])
  const text = useRef<HTMLTextAreaElement>(null)
  const version = useRef(start.revision)
  const saved = useRef(initial && !initial.revision ? null : start.draft)
  const uploaded = useRef(new Set(start.draft.files.filter(f => !f.data).map(f => f.id)))
  const latest = useRef(start.draft)
  const saving = useRef(Promise.resolve())
  const [failedUploads, setFailedUploads] = useState<string[]>([])
  const wide = useIsWide()
  const [uploading, setUploading] = useState(false)
  const current = choices.find(s => s.id === draft.sender_id)
  const total = draft.files.reduce((sum, f) => sum + f.size, 0)
  const max = limit(current?.provider)
  const url = base + '/' + start.id

  function update(patch: Partial<Draft>) {
    const next = { ...latest.current, ...patch }
    if (patch.text !== undefined && !patch.files) next.files = referencedFiles(next, patch.text)
    latest.current = next
    setDraft(next)
    setError('')
    setStatus('待保存')
  }
  const save = useCallback((snapshot: Draft, retryId?: string) => {
    const write = async () => {
      if (saved.current === snapshot && version.current) return
      const pending = snapshot.files.filter(f => !uploaded.current.has(f.id))
      const selected = retryId ? pending.filter(f => f.id === retryId) : pending
      const steps = selected.length ? selected : [undefined]
      const errors: string[] = []
      setUploading(true)
      for (const [index, file] of steps.entries()) {
        if (latest.current === snapshot) {
          setStatus(file ? '附件上传中 ' + (index + 1) + '/' + steps.length : '保存中…')
        }
        const files = snapshot.files.filter(f => uploaded.current.has(f.id) || f === file)
        const payload = { ...snapshot, files: files.map(f => f === file ? f : { ...f, data: undefined }) }
        for (const missing of snapshot.files.filter(f => f.inline && !files.includes(f))) {
          payload.text = removeImage(payload.text, missing.id)
        }
        try {
          const row = await apiRequest<Outgoing>(url + '?revision=' + version.current, {
            method: 'PUT', body: JSON.stringify(payload), timeoutMs: 60000,
          })
          version.current = row.revision
          uploaded.current = new Set(files.map(f => f.id))
          setFailedUploads(snapshot.files.filter(f => !uploaded.current.has(f.id)).map(f => f.id))
        } catch (e) {
          if (file) setFailedUploads(old => [...new Set([...old, file.id])])
          errors.push(errorMessage(e))
          if (!file || (e as {status?: number}).status !== 400) break
        }
      }
      if (errors.length || snapshot.files.some(f => !uploaded.current.has(f.id))) {
        throw new Error(errors[0] ?? '仍有附件待上传')
      }
      saved.current = snapshot
      if (latest.current === snapshot) setStatus('草稿已保存')
    }
    const op = saving.current.then(write)
    saving.current = op.catch(e => {
      if (latest.current === snapshot) setStatus('保存失败 · ' + errorMessage(e))
    }).finally(() => setUploading(false))
    return op
  }, [url])
  useEffect(() => {
    if (saved.current === draft || busy || reading) return
    const timer = window.setTimeout(() => { void save(draft).catch(() => {}) }, 800)
    return () => window.clearTimeout(timer)
  }, [draft, busy, reading, save])
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (reading || saved.current !== draft) { e.preventDefault(); e.returnValue = true }
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [draft, reading])

  async function complete(send: boolean) {
    if (busy || reading) return
    if (failed.length) { setError('请先重试或移除读取失败的文件'); return }
    if (send) {
      const problem = validateRecipients(draft)
      if (problem) { setError(problem); return }
      const hints = warnings(draft.subject, draft.text, draft.files.length)
      if (hints.length && !window.confirm(hints.join('、') + '。继续发送？')) return
    }
    setBusy(true)
    try {
      if (send || draft !== saved.current) await save(draft)
      if (send) {
        await apiRequest(url + '/send?revision=' + version.current, { method: 'POST' })
      }
      finish(send)
    } catch (e) { setError(errorMessage(e)); setStatus('操作失败，请检查本地草稿或发件箱') }
    finally { setBusy(false) }
  }

  function insert(value: string) {
    const el = text.current
    if (!el) return
    const offset = el.selectionStart
    update({ text: draft.text.slice(0, offset) + value + draft.text.slice(el.selectionEnd) })
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(offset + value.length, offset + value.length) })
  }

  async function add(files: File[], inline: boolean) {
    if (reading || busy) return
    const size = files.reduce((sum, f) => sum + f.size, total)
    if (size > max) { setError('附件超限 ' + (size - max) + ' 字节'); return }
    setReading(true)
    const next = [...draft.files]
    let markers = ''
    for (const file of files) {
      try {
        if (!file.size) throw new Error('空文件')
        const id = newUuid()
        const data = await readFile(file)
        next.push({ id, name: file.name, size: file.size, inline, data })
        if (inline) markers += '![图片](' + id + ')'
      } catch { setFailed(old => [...old, { file, inline }]) }
    }
    if (markers && text.current) {
      const el = text.current
      const value = draft.text.slice(0, el.selectionStart) + markers + draft.text.slice(el.selectionEnd)
      update({ files: referencedFiles({ ...draft, files: next }, value), text: value })
    } else update({ files: next })
    setReading(false)
  }

  if (minimized) return <button className="compose-mini" onClick={restore}>{draft.subject || '继续写信'} · {status}</button>
  return <section role="dialog" aria-label="写信" className={'compose-window' + (wide ? '' : ' is-mobile')}
    onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); void add(Array.from(e.dataTransfer.files), false) }}>
    <header><strong>新邮件</strong><button disabled={busy || reading} onClick={minimize}>最小化</button>
      <button disabled={busy || reading} onClick={() => void complete(false)}>保存并关闭</button></header>
    <fieldset disabled={busy || reading} className="compose-scroll">
      <Select ariaLabel="发件账号" value={current?.id ?? ''} placeholder="请选择发件账号"
        options={choices.map(s => ({ value: s.id, label: s.email }))}
        onChange={sender_id => update({ sender_id })} />
      {!current && <small>可在设置 → 编辑账户中启用发信</small>}
      {(['to', 'cc', 'bcc'] as const).map((key, index) => (expanded || !index) && <label key={key}>
        {['收件人','抄送','密送'][index]}
        <input value={draft[key]} onChange={e => update({ [key]: e.target.value })}
          onPaste={e => { const raw = e.clipboardData.getData('text/plain')
            if (!raw) return
            e.preventDefault()
            const input = e.currentTarget
            const value = input.value.slice(0, input.selectionStart ?? 0) + raw + input.value.slice(input.selectionEnd ?? 0)
            update({ [key]: addresses(value).join(', ') })
          }} />
      </label>)}
      <button onClick={() => setExpanded(!expanded)}>{expanded ? '收起抄送和密送' : '抄送 / 密送'}</button>
      <label>主题<input value={draft.subject} onChange={e => update({ subject: e.target.value })} /></label>
      <textarea ref={text} aria-label="邮件内容" value={draft.text} placeholder="输入邮件正文"
        onChange={e => update({ text: e.target.value })} />
      <ComposerFiles files={draft.files} failed={failed} failedUploads={failedUploads} uploading={uploading}
        onRemove={file => update({ files: draft.files.filter(item => item.id !== file.id), text: removeImage(draft.text, file.id) })}
        onRetryUpload={file => void save(draft, file.id).catch(() => {})}
        onRetryFailed={index => { const entry = failed[index]; setFailed(old => old.filter((_, i) => i !== index)); if (entry) void add([entry.file], entry.inline) }}
        onDropFailed={index => setFailed(old => old.filter((_, i) => i !== index))} />
    </fieldset>
    {error && <div role="alert">{error}</div>}
    {total > max && <div role="alert">附件超限 {total - max} 字节，请移除文件</div>}
    <small role="status">{reading ? '读取文件中' : status} · {total} B / {max / 1048576} MiB</small>
    <footer>
      <button className="settings-button is-primary" disabled={!current || busy || reading || uploading || total > max || !!failed.length}
        onClick={() => void complete(true)}>发送</button>
      <label>图片<input hidden type="file" aria-label="插入图片" disabled={busy || reading}
        accept="image/png,image/jpeg,image/webp,image/gif"
        onChange={e => { void add(Array.from(e.target.files ?? []), true); e.target.value = '' }} /></label>
      <button disabled={busy || reading} onClick={() => {
        const address = window.prompt('链接地址')
        if (!address || !text.current) return
        try { insert(link(draft.text.slice(text.current.selectionStart, text.current.selectionEnd), address)) }
        catch { setError('请检查链接地址和文字') }
      }}>链接</button>
      <label>附件<input hidden type="file" aria-label="添加附件" multiple disabled={busy || reading}
        onChange={e => { void add(Array.from(e.target.files ?? []), false); e.target.value = '' }} /></label>
    </footer>
  </section>
}
