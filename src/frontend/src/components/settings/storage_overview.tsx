import { useQuery } from '@tanstack/react-query'
import { apiRequest } from '../../api/client'
import type { schemas } from '../../api/schemaTypes'
import { formatFileSize } from '../../lib/formatSize'

function Amount({ label, bytes }: { label: string; bytes: number }) {
  return <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, paddingBlock: 4 }}>
    <span>{label}</span>
    <strong className="ds-tabular-num" title={bytes.toLocaleString() + ' 字节'}>{formatFileSize(bytes)}</strong>
  </div>
}

export function StorageOverview() {
  const query = useQuery({
    queryKey: ['mail-core', 'storage-overview'],
    queryFn: ({ signal }) => apiRequest<schemas['StorageOverview']>('/api/settings/storage', { signal }),
    retry: false, staleTime: 0,
  })
  const usage = query.data
  const disk = usage?.disk
  return <>
    <div className="settings-section-head">
      <h1>存储</h1>
      <button className="settings-button" disabled={query.isFetching} onClick={() => void query.refetch()}>
        {query.isFetching ? '统计中…' : '刷新用量'}
      </button>
    </div>
    {query.isPending ? <p role="status">正在读取存储用量…</p> : query.isError || !usage ?
      <p role="alert">存储统计未知，请稍后刷新</p> : <>
      <section className="settings-card">
        <h2>数据所在磁盘 · 包含其他应用</h2>
        {disk ? <>
          <progress style={{ width: '100%', accentColor: 'var(--accent)' }} aria-label="磁盘已用比例" max={disk.total} value={disk.used} />
          <Amount label="磁盘总量" bytes={disk.total} />
          <Amount label="已用" bytes={disk.used} />
          <Amount label="可用" bytes={disk.free} />
        </> : <p>磁盘用量未知</p>}
      </section>
      <section className="settings-card">
        <h2>kkmail 文件用量</h2>
        <Amount label="按引用合计" bytes={usage.logical} />
        <Amount label="去重后用量" bytes={usage.unique} />
        <Amount label="去重节省" bytes={usage.saved} />
        <Amount label="其中 · 草稿附件" bytes={usage.drafts} />
        <Amount label="其中 · 发件箱附件" bytes={usage.outbox} />
        <p>按归档记录中的加密文件大小统计，包含原信和单独提取的附件。草稿和发件箱附件包含正文图片。共享文件按引用累加，去重后只计一次。不含数据库、日志和待清理文件。</p>
      </section>
      <section className="settings-card">
        <h2>收信账号 · 按引用统计</h2>
        <p>同一邮件出现在多个目录只计一次。草稿和发件箱另列。</p>
        {!usage.accounts.length && <p>暂无账号</p>}
        {usage.accounts.map(row => <div key={row.email} style={{ paddingBlock: 10, borderTop: '1px solid var(--line)', overflowWrap: 'anywhere' }}>
          <strong>{row.email}</strong>
          <Amount label="原信与附件" bytes={row.total} />
          <Amount label={'附件占比 ' + (row.total ? Number((100 * row.attachments / row.total).toFixed(1)) + '%' : '—')} bytes={row.attachments} />
        </div>)}
      </section>
    </>}
  </>
}
