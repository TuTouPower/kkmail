import DOMPurify from 'dompurify'
DOMPurify.addHook('afterSanitizeAttributes', (node) => { if (node.tagName === 'A') { node.setAttribute('target', '_blank')
    node.setAttribute('rel', 'noopener noreferrer') } })
export function isHtmlBody(bodyType?: string): boolean { return (bodyType || '').toLowerCase().includes('html') }
export function sanitizeMailHtml(html: string): string { return DOMPurify.sanitize(html || '', { USE_PROFILES: { html: true }, WHOLE_DOCUMENT: false, FORBID_TAGS: [
      'script', 'style', 'iframe', 'object', 'embed', 'form', 'input', 'button', 'textarea', 'select', 'base', 'meta', 'link', 'svg', 'math', 'video', 'audio', 'source', 'track', 'details',],
    FORBID_ATTR: ['srcset', 'formaction', 'action', 'ping', 'background'], ALLOW_UNKNOWN_PROTOCOLS: false, }) }
export type MailHtmlClassification = 'plain' | 'light' | 'dark'
export type PreparedMailHtml = { sanitizedHtml: string
  classification: MailHtmlClassification
  hasRemoteImages: boolean }
export type InlineAttachmentCandidate = { content_id?: string | null
  preview_url?: string | null
  is_inline?: boolean }
export type RemoteImageMapping = { url: string
  proxy_url: string }
export function normalizeHeaderContentId(rawId: string | null | undefined): string | null { if (!rawId) return null
  let s = rawId.trim()
  if (s.startsWith('<') && s.endsWith('>')) { s = s.slice(1, -1).trim() }
  if (!s || s.length > 255) return null
  return s.toLowerCase() }
export function normalizeCidUrl(rawUrl: string | null | undefined): string | null { if (!rawUrl) return null
  let s = rawUrl.trim()
  if (!s.toLowerCase().startsWith('cid:')) return null
  s = s.slice(4).trim()
  if (s.startsWith('<') && s.endsWith('>')) { s = s.slice(1, -1).trim() }
  try { s = decodeURIComponent(s) } catch { return null }
  if (s.startsWith('<') && s.endsWith('>')) { s = s.slice(1, -1).trim() }
  if (!s || s.length > 255) return null
  return s.toLowerCase() }
export function normalizeCid(rawCid: string | null | undefined): string { if (!rawCid) return ''
  return (rawCid.trim().toLowerCase().startsWith('cid:') ? normalizeCidUrl(rawCid) : normalizeHeaderContentId(rawCid)) ?? '' }
export function rewriteCidImages(html: string, attachments?: InlineAttachmentCandidate[],): string { if (!html || !attachments || attachments.length === 0) { return html || '' }
  const cidMap = new Map<string, string>()
  const conflicted = new Set<string>()
  for (const att of attachments) { if (att.is_inline === false) continue
    const norm = normalizeHeaderContentId(att.content_id)
    if (!norm) continue
    if (cidMap.has(norm)) { conflicted.add(norm) } else if (att.preview_url) { cidMap.set(norm, att.preview_url) } else { cidMap.set(norm, '') } }
  for (const conf of conflicted) { cidMap.delete(conf) }
  if (cidMap.size === 0) { return html }
  const doc = new DOMParser().parseFromString(html, 'text/html')
  const images = doc.querySelectorAll('img')
  let modified = false
  for (const img of Array.from(images)) { const src = img.getAttribute('src') || ''
    const norm = normalizeCidUrl(src)
    if (norm) { const previewUrl = cidMap.get(norm)
      if (previewUrl) { img.setAttribute('src', previewUrl)
        modified = true } } }
  if (!modified) { return html }
  return doc.body ? doc.body.innerHTML : html }
export function normalizeRemoteImageUrl(raw: string | null | undefined): string | null { if (!raw) return null
  let url = raw.trim()
  if (!url) return null
  if (url.startsWith('//')) url = `https:${url}`
  if (!/^https?:\/\//i.test(url)) return null
  return url }
export function rewriteRemoteImages(html: string, remoteImages?: RemoteImageMapping[],): string { if (!html || !remoteImages || remoteImages.length === 0) { return html || '' }
  const mapping = new Map<string, string>()
  for (const item of remoteImages) { const key = normalizeRemoteImageUrl(item.url)
    if (key && item.proxy_url) { mapping.set(key, item.proxy_url) } }
  if (mapping.size === 0) { return html }
  const doc = new DOMParser().parseFromString(html, 'text/html')
  let modified = false
  const images = doc.querySelectorAll('img')
  for (const img of Array.from(images)) { const src = normalizeRemoteImageUrl(img.getAttribute('src'))
    if (src && mapping.has(src)) { img.setAttribute('src', mapping.get(src)!)
      modified = true } }
  const bgUrlPattern = /url\(\s*(['"]?)([^'")>\s]+)\1\s*\)/gi
  const styledEls = doc.querySelectorAll('*[style]')
  for (const el of Array.from(styledEls)) { const style = el.getAttribute('style') || ''
    if (/url\(/i.test(style)) { let changed = false
      const newStyle = style.replace(bgUrlPattern, (match, _quote, url) => { const normalized = normalizeRemoteImageUrl(url)
        if (normalized && mapping.has(normalized)) { changed = true
          return `url("${mapping.get(normalized)!}")` }
        return match })
      if (changed) { el.setAttribute('style', newStyle)
        modified = true } } }
  if (!modified) { return html }
  return doc.body ? doc.body.innerHTML : html }
export function hasRemoteImages(sanitizedHtml: string): boolean { if (!sanitizedHtml) return false
  const doc = new DOMParser().parseFromString(sanitizedHtml, 'text/html')
  const images = doc.querySelectorAll('img')
  for (const img of Array.from(images)) { const src = (img.getAttribute('src') || '').trim()
    if (/^(?:https?:|\/\/)/i.test(src)) { return true } }
  const styledEls = doc.querySelectorAll('*[style]')
  for (const el of Array.from(styledEls)) { const style = el.getAttribute('style') || ''
    if (/url\(\s*['"]?(?:https?:|\/\/)/i.test(style)) { return true } }
  return false }
// Single brightness authority: mirrors src/mail_core/blobs/archive.py
// (Rec.709 relative luminance, dark below 0.32).
const REC709_RED = 0.2126
const REC709_GREEN = 0.7152
const REC709_BLUE = 0.0722
const DARK_LUMINANCE_THRESHOLD = 0.32

function classifyLuminance(r: number, g: number, b: number): 'light' | 'dark' {
  const luminance = (REC709_RED * r + REC709_GREEN * g + REC709_BLUE * b) / 255
  return luminance < DARK_LUMINANCE_THRESHOLD ? 'dark' : 'light'
}

function parseColorBrightness(colorStr: string): 'light' | 'dark' | null {
  const s = colorStr.trim().toLowerCase()
  if (s === 'white') return 'light'
  if (s === 'black') return 'dark'
  const hex3 = /^#([0-9a-f])([0-9a-f])([0-9a-f])$/i.exec(s)
  if (hex3) {
    return classifyLuminance(
      parseInt(hex3[1] + hex3[1], 16),
      parseInt(hex3[2] + hex3[2], 16),
      parseInt(hex3[3] + hex3[3], 16),
    )
  }
  const hex6 = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/i.exec(s)
  if (hex6) {
    return classifyLuminance(parseInt(hex6[1], 16), parseInt(hex6[2], 16), parseInt(hex6[3], 16))
  }
  const rgb = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i.exec(s)
  if (rgb) {
    return classifyLuminance(parseInt(rgb[1], 10), parseInt(rgb[2], 10), parseInt(rgb[3], 10))
  }
  return null
}
function classifySanitizedMailHtml(sanitized: string): MailHtmlClassification { if (!sanitized) return 'plain'
  if (!/bgcolor|background|color/i.test(sanitized)) { return 'plain' }
  const doc = new DOMParser().parseFromString(sanitized, 'text/html')
  const elements = doc.querySelectorAll('*')
  let hasExplicitLight = false
  let hasExplicitDark = false
  for (const el of Array.from(elements)) { const bgcolor = el.getAttribute('bgcolor')
    if (bgcolor) { const b = parseColorBrightness(bgcolor)
      if (b === 'light') hasExplicitLight = true
      if (b === 'dark') hasExplicitDark = true }
    const style = el.getAttribute('style') || ''
    if (style) { const bgMatch = /background(?:-color)?\s*:\s*([^;!]+)/i.exec(style)
      if (bgMatch) { const b = parseColorBrightness(bgMatch[1])
        if (b === 'light') hasExplicitLight = true
        if (b === 'dark') hasExplicitDark = true } } }
  if (hasExplicitLight) return 'light'
  if (hasExplicitDark) return 'dark'
  return 'plain' }
export function prepareMailHtml(html: string, attachments?: InlineAttachmentCandidate[], remoteImages?: RemoteImageMapping[], serverColorHint?: string | null,): PreparedMailHtml {
  const cidHtml = rewriteCidImages(html, attachments)
  const rewritten = remoteImages && remoteImages.length > 0 ? rewriteRemoteImages(cidHtml, remoteImages) : cidHtml
  const sanitizedHtml = sanitizeMailHtml(rewritten)
  const hasRemote = remoteImages && remoteImages.length > 0
    ? hasRemoteImages(sanitizeMailHtml(cidHtml))
    : hasRemoteImages(sanitizedHtml)
  const classification: MailHtmlClassification = serverColorHint === 'dark' || serverColorHint === 'light' ? serverColorHint : classifySanitizedMailHtml(sanitizedHtml)
  return { sanitizedHtml, classification, hasRemoteImages: hasRemote, } }
export function classifyMailHtml(html: string, attachments?: InlineAttachmentCandidate[], remoteImages?: RemoteImageMapping[],): MailHtmlClassification {
  if (!html || typeof html !== 'string') return 'plain'
  return prepareMailHtml(html, attachments, remoteImages).classification }
export type MailSrcdocOptions = { loadRemoteImages?: boolean
  theme?: 'light' | 'dark'
  classification?: MailHtmlClassification
  preparedHtml?: PreparedMailHtml
  darkModeInvert?: boolean }
export function buildMailSrcdoc(html: string, opts: MailSrcdocOptions = {}): string { const csp = "default-src 'none'; img-src 'self' data: cid:; style-src 'unsafe-inline'; font-src data:"
  const theme = opts.theme || 'light'
  const sanitizedHtml = opts.preparedHtml?.sanitizedHtml ?? sanitizeMailHtml(html)
  const classification = opts.classification ?? opts.preparedHtml?.classification ?? classifySanitizedMailHtml(sanitizedHtml)
  const isDark = theme === 'dark'
  const isLightClass = classification === 'light'
  const shouldInvert = isDark && isLightClass && opts.darkModeInvert !== false
  const isDarkPlain = isDark && !shouldInvert && classification !== 'light'
  const bg = isDarkPlain ? '#222729' : '#ffffff'
  const text = isDarkPlain ? '#FFFFFF' : '#202124'
  const linkColor = isDarkPlain ? '#0A84FF' : '#0066CC'
  const bodyStyle = `margin:0;font:14px/1.55 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;word-wrap:break-word;background:${bg};color:${text}`
  const linkStyle = `a{color:${linkColor}}`
  const widthStyle = `html,body{max-width:100%}div,table,td,th{width:auto !important;max-width:100% !important;height:auto}img{max-width:100%;height:auto}`
  const invertStyle = shouldInvert ? 'html{filter:invert(100%) hue-rotate(180deg);background:#ffffff}img,video,canvas{filter:invert(100%) hue-rotate(180deg) drop-shadow(0 0 1px rgba(0, 0, 0, 0.75))}' : ''
  const colorScheme = isDark ? 'dark' : 'light'
  const scrollbarStyle = isDark
    ? ':root{color-scheme:dark}html{scrollbar-width:thin;scrollbar-color:rgba(255,255,255,0.28) transparent}::-webkit-scrollbar{width:8px;height:8px}::-webkit-scrollbar-track{background:transparent}::-webkit-scrollbar-thumb{background:rgba(255,255,255,0.28);border-radius:4px}::-webkit-scrollbar-thumb:hover{background:rgba(255,255,255,0.45)}'
    : ':root{color-scheme:light}html{scrollbar-width:thin;scrollbar-color:rgba(0,0,0,0.28) transparent}::-webkit-scrollbar{width:8px;height:8px}::-webkit-scrollbar-track{background:transparent}::-webkit-scrollbar-thumb{background:rgba(0,0,0,0.28);border-radius:4px}::-webkit-scrollbar-thumb:hover{background:rgba(0,0,0,0.45)}'
  return `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="referrer" content="no-referrer"><meta name="color-scheme" content="${colorScheme}"><meta http-equiv="Content-Security-Policy" content="${csp}"><base target="_blank" rel="noopener noreferrer"><style>${scrollbarStyle}${invertStyle}body{${bodyStyle}}${linkStyle}${widthStyle}</style></head><body>${sanitizedHtml}</body></html>`
}
export const MAIL_IFRAME_SANDBOX = 'allow-popups allow-popups-to-escape-sandbox'
