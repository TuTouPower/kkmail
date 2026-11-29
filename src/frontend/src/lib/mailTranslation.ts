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
    return restored.trim()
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
