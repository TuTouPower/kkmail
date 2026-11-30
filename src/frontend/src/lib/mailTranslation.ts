/**
 * t103: visible-text extraction and write-back for in-place body translation.
 *
 * Only visible text nodes are extracted: no HTML, link targets, headers,
 * attachment metadata or hidden content ever leaves the reader. Translations
 * are written back with textContent so they can never introduce executable
 * markup; the caller still runs the result through the normal sanitize +
 * sandboxed srcdoc path.
 */

const SKIP_TAGS = new Set([
  'script', 'style', 'head', 'noscript', 'template', 'svg', 'math',
  'iframe', 'object', 'embed', 'button', 'input', 'select', 'textarea',
])

function isHiddenElement(el: Element): boolean {
  if (el.hasAttribute('hidden')) return true
  if ((el.getAttribute('aria-hidden') || '').toLowerCase() === 'true') return true
  const style = (el.getAttribute('style') || '').toLowerCase()
  if (/display\s*:\s*none/.test(style) || /visibility\s*:\s*hidden/.test(style)) return true
  if (el.tagName === 'INPUT' && (el.getAttribute('type') || '').toLowerCase() === 'hidden') return true
  return false
}

function visibleTextNodes(sanitizedHtml: string): Text[] {
  const doc = new DOMParser().parseFromString(sanitizedHtml || '', 'text/html')
  const out: Text[] = []
  const walk = (node: Node) => {
    if (node.nodeType === 3) {
      const text = node as Text
      if (text.textContent && text.textContent.trim()) out.push(text)
      return
    }
    if (node.nodeType !== 1) return
    const el = node as Element
    const tag = el.tagName.toLowerCase()
    if (SKIP_TAGS.has(tag) || isHiddenElement(el)) return
    for (const child of Array.from(el.childNodes)) walk(child)
  }
  for (const child of Array.from(doc.body.childNodes)) walk(child)
  return out
}

/** Extract visible plain-text segments from already sanitized mail HTML. */
export function extractVisibleTextSegments(sanitizedHtml: string): string[] {
  return visibleTextNodes(sanitizedHtml).map((node) => node.textContent || '')
}

/**
 * Write translations back into the same document structure by index.
 * Throws instead of partially writing when counts disagree, so a stale or
 * malformed response can never corrupt the displayed body.
 */
export function applyTranslationsToHtml(sanitizedHtml: string, translations: string[]): string {
  const nodes = visibleTextNodes(sanitizedHtml)
  if (nodes.length !== translations.length) {
    throw new Error('译文与正文片段数量不一致')
  }
  nodes.forEach((node, index) => {
    node.textContent = translations[index]
  })
  return nodes[0]?.ownerDocument?.body?.innerHTML ?? ''
}

/** Count Unicode code points the same way the server measures segment length. */
export function unicodeLength(text: string): number {
  return Array.from(text).length
}

export interface LongSegmentSplit {
  /** Visible pieces to translate, in order. */
  cores: string[]
  /** Original whitespace gaps: gaps.length === cores.length + 1. */
  gaps: string[]
}

/** Collect only real `{{KKn}}` placeholders; ordinary braces stay ordinary text. */
function collectTokenSpans(chars: string[]): Array<[number, number]> {
  const spans: Array<[number, number]> = []
  let cursor = 0
  while (cursor < chars.length - 1) {
    if (chars[cursor] !== '{' || chars[cursor + 1] !== '{') {
      cursor += 1
      continue
    }
    let end = cursor + 2
    if (chars[end] !== 'K' || chars[end + 1] !== 'K') {
      cursor += 1
      continue
    }
    end += 2
    const digitsStart = end
    while (end < chars.length && /[0-9]/.test(chars[end])) end += 1
    if (
      end > digitsStart
      && end + 1 < chars.length
      && chars[end] === '}'
      && chars[end + 1] === '}'
    ) {
      spans.push([cursor, end + 2])
      cursor = end + 2
      continue
    }
    cursor += 1
  }
  return spans
}

/** Prefer sentence punctuation, then whitespace, then a hard code-point cut. */
function chooseCut(chars: string[], index: number, maxChars: number): number {
  const limit = index + Math.max(1, maxChars)
  let cut = Math.min(limit, chars.length)
  if (cut < chars.length) {
    const floor = index + Math.max(1, Math.floor(maxChars / 2))
    for (let i = cut; i > floor; i -= 1) {
      if (/[。！？!?.;；:：]/u.test(chars[i - 1])) return i
    }
    for (let i = cut; i > floor; i -= 1) {
      if (/\s/u.test(chars[i - 1])) return i
    }
  }
  return cut
}

function avoidTokenSplit(
  spans: Array<[number, number]>,
  cursor: number,
  start: number,
  cut: number,
): { cut: number; cursor: number } {
  while (cursor < spans.length && spans[cursor][1] <= cut) cursor += 1
  const span = spans[cursor]
  if (span && cut > span[0] && cut < span[1]) {
    if (span[0] > start) return { cut: span[0], cursor }
    return { cut: span[1], cursor: cursor + 1 }
  }
  return { cut, cursor }
}

/**
 * Split a single over-limit segment at sentence or whitespace boundaries so
 * every piece fits the server character budget. Boundary whitespace is pulled
 * into gaps and restored by stable gap index, preserving layout; internal
 * whitespace stays in the core text. `{{KKn}}` placeholders are atomic.
 */
export function splitLongSegment(text: string, maxChars: number): LongSegmentSplit {
  const chars = Array.from(text)
  const tokenSpans = chars.length > maxChars ? collectTokenSpans(chars) : []
  let tokenCursor = 0
  const cores: string[] = []
  const gaps: string[] = ['']
  let index = 0
  const pushGap = (gap: string) => {
    gaps[gaps.length - 1] += gap
  }
  while (index < chars.length) {
    let whitespaceEnd = index
    while (whitespaceEnd < chars.length && /\s/u.test(chars[whitespaceEnd])) whitespaceEnd += 1
    if (whitespaceEnd > index) {
      pushGap(chars.slice(index, whitespaceEnd).join(''))
      index = whitespaceEnd
      continue
    }
    const safe = avoidTokenSplit(tokenSpans, tokenCursor, index, chooseCut(chars, index, maxChars))
    tokenCursor = safe.cursor
    const raw = chars.slice(index, safe.cut).join('')
    const trailingMatch = raw.match(/(\s*)$/u)
    const trailing = trailingMatch?.[1] ?? ''
    const core = raw.slice(0, raw.length - trailing.length)
    if (core) {
      cores.push(core)
      gaps.push(trailing)
    } else {
      pushGap(raw)
    }
    index = safe.cut
  }
  return { cores, gaps }
}

/** Reassemble a split segment from translated cores and the original gaps. */
export function joinLongSegment(cores: string[], gaps: string[]): string {
  let out = gaps[0] ?? ''
  for (let i = 0; i < cores.length; i += 1) {
    out += cores[i]
    out += gaps[i + 1] ?? ''
  }
  return out
}

const LITERAL_PATTERN = /(https?:\/\/[^\s<>]+|www\.[^\s<>]+|\b\d{4,12}\b)/g

export type ProtectedLiterals = Array<Array<[string, string]>>

/**
 * Protect URLs and verification codes with {{KKn}} placeholders before
 * translation, mirroring mail_core.translation.service so both paths preserve
 * these values verbatim (t103 AC-006).
 */
export function protectLiterals(texts: string[]): { segments: string[]; literals: ProtectedLiterals } {
  let counter = 0
  const literals: ProtectedLiterals = []
  const segments = texts.map((text) => {
    const own: Array<[string, string]> = []
    const protectedText = text.replace(LITERAL_PATTERN, (match) => {
      const token = `{{KK${counter++}}}`
      own.push([token, match])
      return token
    })
    literals.push(own)
    return protectedText
  })
  return { segments, literals }
}

/** Restore protected literals into translated segments, in index order. */
export function restoreLiterals(translations: string[], literals: ProtectedLiterals): string[] {
  return translations.map((text, index) => {
    let restored = text
    for (const [token, value] of literals[index] ?? []) {
      restored = restored.includes(token) ? restored.replaceAll(token, value) : `${restored} ${value}`
    }
    return restored
  })
}

/** Split a plain-text body into paragraphs, preserving the exact separators. */
export function splitPlainText(body: string): { segments: string[]; separators: string[] } {
  const parts = body.split(/(\n[ \t]*\n+)/)
  const segments: string[] = []
  const separators: string[] = []
  for (let i = 0; i < parts.length; i += 2) {
    segments.push(parts[i])
    if (i + 1 < parts.length) separators.push(parts[i + 1])
  }
  while (segments.length > 1 && !segments[0].trim()) {
    segments.shift()
    separators.shift()
  }
  while (segments.length > 1 && !segments[segments.length - 1].trim()) {
    segments.pop()
    separators.pop()
  }
  return { segments, separators }
}

/** Reassemble a translated plain-text body with its original paragraph breaks. */
export function joinPlainText(segments: string[], separators: string[]): string {
  let out = ''
  for (let i = 0; i < segments.length; i += 1) {
    out += segments[i]
    if (i < separators.length) out += separators[i]
  }
  return out
}
