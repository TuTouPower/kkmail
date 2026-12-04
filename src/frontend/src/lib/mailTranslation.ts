const SKIP_TAGS = new Set(['script', 'style', 'head', 'noscript', 'template', 'svg', 'math', 'iframe', 'object', 'embed', 'button', 'input', 'select', 'textarea',])
function isHiddenElement(el: Element): boolean { if (el.hasAttribute('hidden')) return true
  if ((el.getAttribute('aria-hidden') || '').toLowerCase() === 'true') return true
  const style = (el.getAttribute('style') || '').toLowerCase()
  if (/display\s*:\s*none/.test(style) || /visibility\s*:\s*hidden/.test(style)) return true
  if (el.tagName === 'INPUT' && (el.getAttribute('type') || '').toLowerCase() === 'hidden') return true
  return false }
function visibleTextNodes(sanitizedHtml: string): Text[] { const doc = new DOMParser().parseFromString(sanitizedHtml || '', 'text/html')
  const out: Text[] = []
  const walk = (node: Node) => { if (node.nodeType === 3) { const text = node as Text
      if (text.textContent && text.textContent.trim()) out.push(text)
      return }
    if (node.nodeType !== 1) return
    const el = node as Element
    const tag = el.tagName.toLowerCase()
    if (SKIP_TAGS.has(tag) || isHiddenElement(el)) return
    for (const child of Array.from(el.childNodes)) walk(child) }
  for (const child of Array.from(doc.body.childNodes)) walk(child)
  return out }
export function extractVisibleTextSegments(sanitizedHtml: string): string[] { return visibleTextNodes(sanitizedHtml).map((node) => node.textContent || '') }
export function applyTranslationsToHtml(sanitizedHtml: string, translations: string[]): string { const nodes = visibleTextNodes(sanitizedHtml)
  if (nodes.length !== translations.length) { throw new Error('译文与正文片段数量不一致') }
  nodes.forEach((node, index) => { node.textContent = translations[index] })
  return nodes[0]?.ownerDocument?.body?.innerHTML ?? '' }
export function unicodeLength(text: string): number { return Array.from(text).length }
export interface LongSegmentSplit { cores: string[]
  gaps: string[] }
function collectTokenSpans(chars: string[]): Array<[number, number]> { const spans: Array<[number, number]> = []
  let cursor = 0
  while (cursor < chars.length - 1) { if (chars[cursor] !== '{' || chars[cursor + 1] !== '{') { cursor += 1
      continue }
    let end = cursor + 2
    if (chars[end] !== 'K' || chars[end + 1] !== 'K') { cursor += 1
      continue }
    end += 2
    const digitsStart = end
    while (end < chars.length && /[0-9]/.test(chars[end])) end += 1
    if (end > digitsStart && end + 1 < chars.length && chars[end] === '}' && chars[end + 1] === '}') { spans.push([cursor, end + 2])
      cursor = end + 2
      continue }
    cursor += 1 }
  return spans }
function chooseCut(chars: string[], index: number, maxChars: number): number { const limit = index + Math.max(1, maxChars)
  let cut = Math.min(limit, chars.length)
  if (cut < chars.length) { const floor = index + Math.max(1, Math.floor(maxChars / 2))
    for (let i = cut; i > floor; i -= 1) { if (/[。！？!?.;；:：]/u.test(chars[i - 1])) return i }
    for (let i = cut; i > floor; i -= 1) { if (/\s/u.test(chars[i - 1])) return i } }
  return cut }
function avoidTokenSplit(spans: Array<[number, number]>, cursor: number, start: number, cut: number,): { cut: number; cursor: number } {
  while (cursor < spans.length && spans[cursor][1] <= cut) cursor += 1
  const span = spans[cursor]
  if (span && cut > span[0] && cut < span[1]) { if (span[0] > start) return { cut: span[0], cursor }
    return { cut: span[1], cursor: cursor + 1 } }
  return { cut, cursor } }
export function splitLongSegment(text: string, maxChars: number): LongSegmentSplit { const chars = Array.from(text)
  const tokenSpans = chars.length > maxChars ? collectTokenSpans(chars) : []
  let tokenCursor = 0
  const cores: string[] = []
  const gaps: string[] = ['']
  let index = 0
  const pushGap = (gap: string) => { gaps[gaps.length - 1] += gap }
  while (index < chars.length) { let whitespaceEnd = index
    while (whitespaceEnd < chars.length && /\s/u.test(chars[whitespaceEnd])) whitespaceEnd += 1
    if (whitespaceEnd > index) { pushGap(chars.slice(index, whitespaceEnd).join(''))
      index = whitespaceEnd
      continue }
    const safe = avoidTokenSplit(tokenSpans, tokenCursor, index, chooseCut(chars, index, maxChars))
    tokenCursor = safe.cursor
    const raw = chars.slice(index, safe.cut).join('')
    const trailingMatch = raw.match(/(\s*)$/u)
    const trailing = trailingMatch?.[1] ?? ''
    const core = raw.slice(0, raw.length - trailing.length)
    if (core) { cores.push(core)
      gaps.push(trailing) } else { pushGap(raw) }
    index = safe.cut }
  return { cores, gaps } }
export function joinLongSegment(cores: string[], gaps: string[]): string { let out = gaps[0] ?? ''
  for (let i = 0; i < cores.length; i += 1) { out += cores[i]
    out += gaps[i + 1] ?? '' }
  return out }
const LITERAL_PATTERN = /(https?:\/\/[^\s<>]+|www\.[^\s<>]+|\b\d{4,12}\b)/g
export type ProtectedLiterals = Array<Array<[string, string]>>
export function protectLiterals(texts: string[]): { segments: string[]; literals: ProtectedLiterals } { let counter = 0
  const literals: ProtectedLiterals = []
  const segments = texts.map((text) => { const own: Array<[string, string]> = []
    const protectedText = text.replace(LITERAL_PATTERN, (match) => { const token = `{{KK${counter++}}}`
      own.push([token, match])
      return token })
    literals.push(own)
    return protectedText })
  return { segments, literals } }
export function restoreLiterals(translations: string[], literals: ProtectedLiterals): string[] { return translations.map((text, index) => { let restored = text
    for (const [token, value] of literals[index] ?? []) { restored = restored.includes(token) ? restored.replaceAll(token, value) : `${restored} ${value}` }
    return restored }) }
export function splitPlainText(body: string): { segments: string[]; separators: string[] } { const parts = body.split(/(\n[ \t]*\n+)/)
  const segments: string[] = []
  const separators: string[] = []
  for (let i = 0; i < parts.length; i += 2) { segments.push(parts[i])
    if (i + 1 < parts.length) separators.push(parts[i + 1]) }
  while (segments.length > 1 && !segments[0].trim()) { segments.shift()
    separators.shift() }
  while (segments.length > 1 && !segments[segments.length - 1].trim()) { segments.pop()
    separators.pop() }
  return { segments, separators } }
export function joinPlainText(segments: string[], separators: string[]): string { let out = ''
  for (let i = 0; i < segments.length; i += 1) { out += segments[i]
    if (i < separators.length) out += separators[i] }
  return out }
