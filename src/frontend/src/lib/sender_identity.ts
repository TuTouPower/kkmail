import type { schemas } from '../api/schemaTypes'

type Sender = schemas['SenderOut']

export function selectSender(available: Sender[], accountId?: string, chosenId?: string) {
  const id = chosenId ?? accountId
  return available.find(s => s.available && (id ? s.id === id : s.is_default))
}
