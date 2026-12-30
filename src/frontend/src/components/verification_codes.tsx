import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { apiRequest } from '../api/client'
import { mailCoreToMailItem, type MailCoreMessage } from '../api/mailCore'
import { copyTextToClipboard } from '../lib/clipboard'
import { useMailStore } from '../store/mailStore'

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

export function RecentCodes() {
  const [open, setOpen] = useState(false)
  const hidden = useMailStore(s => s.hideCodes)
  const records = useQuery({
    queryKey: ['mail-core', 'recent-codes'],
    queryFn: ({ signal }) => apiRequest<MailCoreMessage[]>('/api/mail/verification-codes', { signal }),
    enabled: open, gcTime: 0, staleTime: 0, retry: false,
  })
  return <details open={open} onToggle={e => setOpen(e.currentTarget.open)} style={{ fontSize: 12, maxHeight: '40dvh', overflowY: 'auto' }}>
    <summary style={{ cursor: 'pointer' }}>近期验证码</summary>
    <label><input type="checkbox" checked={hidden} onChange={() => useMailStore.setState({ hideCodes: !hidden })} />隐藏验证码和摘要中的数字（原文除外）</label>
    <button className="sort-btn" disabled={records.isFetching} onClick={() => void records.refetch()}>刷新验证码</button>
    {open && (records.isFetching ? <p>正在读取…</p> : records.isError ? <p role="alert">验证码读取失败</p> :
      !records.data?.length ? <p>最近 24 小时收件箱暂无验证码</p> : records.data.map(m => (
        <div key={m.id} style={{ borderTop: '1px solid var(--line)', paddingBlock: 6, overflowWrap: 'anywhere' }}>
          <button className="sort-btn" onClick={() => {
            useMailStore.setState({ linkedMail: mailCoreToMailItem(m), selectedKey: m.id, mobileView: 'detail' })
            setOpen(false)
          }}>打开原信</button> {m.from_address} → {m.verification?.recipient || m.account_email}
          <div>{m.sort_time && new Date(m.sort_time).toLocaleString()}
            {m.verification?.expires_at && ' · 预计过期 ' + new Date(m.verification.expires_at).toLocaleString()}</div>
          <CodeButtons codes={m.verification?.codes} />
        </div>
      )))}
  </details>
}
