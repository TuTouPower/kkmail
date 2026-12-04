export function displayName(from?: string): string { const raw = (from || '').trim()
  if (!raw) return ''
  const angled = raw.match(/^\s*"?([^"<]*)"?\s*<[^>]+>\s*$/)
  if (angled) { const name = angled[1].trim().replace(/^"|"$/g, '')
    if (name) return name }
  if (raw.includes('@') && !raw.includes(' ')) { return raw.split('@')[0] || raw }
  return raw.replace(/<[^>]*>/g, '').replace(/^"|"$/g, '').trim() || raw }
export function displayEmail(from?: string): string { const raw = (from || '').trim()
  if (!raw) return ''
  const angled = raw.match(/<([^>]+)>/)
  if (angled) { return angled[1].trim() }
  return raw.split(/\s+/).find((token) => token.includes('@')) || '' }
