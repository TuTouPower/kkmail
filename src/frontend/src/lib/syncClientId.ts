/** Client request id for one sync intent (1–64 chars, idempotency key). */
export function newSyncClientRequestId(): string {
  const random = typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(16).slice(2)}`
  return random.slice(0, 64)
}
