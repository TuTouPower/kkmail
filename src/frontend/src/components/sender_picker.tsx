import { useQuery } from '@tanstack/react-query'
import { apiRequest } from '../api/client'
import type { schemas } from '../api/schemaTypes'
import { Select } from '../design-system/Select'
import { selectSender } from '../lib/sender_identity'
import { useMailStore } from '../store/mailStore'

export default function SenderPicker() {
  const view = useMailStore(s => s.view)
  const chosen = useMailStore(s => s.senderId)
  const settingsOpen = useMailStore(s => s.settingsOpen)
  const { data, isError } = useQuery({
    queryKey: ['senders'],
    queryFn: () => apiRequest<schemas['SenderOut'][]>('/api/senders'),
    enabled: !settingsOpen,
    retry: false,
    staleTime: 0,
  })
  const senders = isError || !Array.isArray(data) ? [] : data.filter(s => s.available)
  if (!chosen && !senders.length) return null
  const current = selectSender(senders, 'accountId' in view ? view.accountId : undefined, chosen)
  return <div className="settings-field">
    <span>发件人</span>
    <Select ariaLabel="发件人" value={current?.id ?? ''} disabled={!senders.length}
      placeholder={chosen ? '身份已失效，请重新选择' : '选择发件账号'}
      options={senders.map(s => ({ value: s.id, label: s.email }))}
      onChange={senderId => useMailStore.setState({ senderId })} />
    {current && <span style={{ overflowWrap: 'anywhere' }}>{current.email}</span>}
  </div>
}
