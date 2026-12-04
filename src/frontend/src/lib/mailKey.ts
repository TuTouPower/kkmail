export function hasMailId(m: { id?: string | null }): m is { id: string } { return typeof m?.id === 'string' && m.id.trim().length > 0 }
export function mailKey(m: { id: string }): string { const id = typeof m?.id === 'string' ? m.id.trim() : ''
  if (!id) throw new Error('mailKey requires a non-empty message id')
  return id }
