export type KkmailRuntimeConfig = { apiBase?: string }
declare global { interface Window { __KKMAIL_CONFIG__?: KkmailRuntimeConfig } }
function validateApiBase(raw: string): string { if (!raw) return ''
  let url: URL
  try { url = new URL(raw) } catch { return '' }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return ''
  if (url.username || url.password) return ''
  if (!url.hostname) return ''
  return raw.replace(/\/+$/, '') }
export function apiBaseUrl(): string { const runtime = typeof window === 'undefined' ? undefined : window.__KKMAIL_CONFIG__?.apiBase
  const runtimeValue = String(runtime ?? '').trim()
  if (runtimeValue) return validateApiBase(runtimeValue)
  return validateApiBase(String(import.meta.env.VITE_API_BASE || '').trim()) }
