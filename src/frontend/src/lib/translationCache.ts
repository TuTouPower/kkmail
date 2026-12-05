export type CacheEngine = 'browser' | 'server'

export interface CachedTranslation { translatedBody: string
  targetLang: string
  engine: CacheEngine }

interface StoredEntry extends CachedTranslation { fingerprint: string
  updatedAt: number }

type CacheMap = Record<string, StoredEntry>

export const TRANSLATION_CACHE_KEY = 'kkmail.translation.cache.v1'
export const TRANSLATION_CACHE_MAX_ENTRIES = 50
export const TRANSLATION_CACHE_MAX_CHARS = 2_000_000

function getStorage(): Storage | null { try { if (typeof localStorage === 'undefined') return null
    return localStorage } catch { return null } }

/** Stable, reload-safe fingerprint over body type and content. */
export function bodyFingerprint(body: string, bodyType?: string | null): string { const text = `${(bodyType || '').toLowerCase()}\u0000${body}`
  let hash = 0x811c9dc5
  for (let index = 0; index < text.length; index += 1) { hash ^= text.charCodeAt(index)
    hash = Math.imul(hash, 0x01000193) }
  return `${text.length}:${(hash >>> 0).toString(36)}` }

function codePointLength(text: string): number { return Array.from(text).length }

function readMap(storage: Storage): CacheMap { try { const raw = storage.getItem(TRANSLATION_CACHE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {}
    const out: CacheMap = {}
    for (const [messageId, value] of Object.entries(parsed)) { if (!value || typeof value !== 'object') continue
      const entry = value as Partial<StoredEntry>
      if ( typeof entry.fingerprint !== 'string' || typeof entry.translatedBody !== 'string' || typeof entry.targetLang !== 'string' || (entry.engine !== 'browser' && entry.engine !== 'server') || typeof entry.updatedAt !== 'number' ) continue
      out[messageId] = { fingerprint: entry.fingerprint, translatedBody: entry.translatedBody, targetLang: entry.targetLang, engine: entry.engine, updatedAt: entry.updatedAt } }
    return out } catch { return {} } }

function writeMap(storage: Storage, map: CacheMap): boolean { try { storage.setItem(TRANSLATION_CACHE_KEY, JSON.stringify(map))
    return true } catch { return false } }

function totalChars(map: CacheMap): number { return Object.values(map).reduce((sum, entry) => sum + codePointLength(entry.translatedBody), 0) }

function oldestKey(map: CacheMap): string | null { let oldest: string | null = null
  let oldestAt = Number.POSITIVE_INFINITY
  for (const [key, entry] of Object.entries(map)) { if (entry.updatedAt < oldestAt) { oldestAt = entry.updatedAt
      oldest = key } }
  return oldest }

function evict(map: CacheMap): void { while (Object.keys(map).length > TRANSLATION_CACHE_MAX_ENTRIES || totalChars(map) > TRANSLATION_CACHE_MAX_CHARS) { const key = oldestKey(map)
    if (key === null) return
    delete map[key] } }

export function readTranslationCache(messageId: string, fingerprint: string): CachedTranslation | null { const storage = getStorage()
  if (!storage || !messageId) return null
  const map = readMap(storage)
  const entry = map[messageId]
  if (!entry) return null
  if (entry.fingerprint !== fingerprint) { delete map[messageId]
    writeMap(storage, map)
    return null }
  return { translatedBody: entry.translatedBody, targetLang: entry.targetLang, engine: entry.engine } }

export function writeTranslationCache(messageId: string, fingerprint: string, translation: CachedTranslation): void { const storage = getStorage()
  if (!storage || !messageId) return
  const map = readMap(storage)
  map[messageId] = { fingerprint, translatedBody: translation.translatedBody, targetLang: translation.targetLang, engine: translation.engine, updatedAt: Date.now() }
  evict(map)
  writeMap(storage, map) }

export function removeTranslationCache(messageId: string): void { const storage = getStorage()
  if (!storage || !messageId) return
  const map = readMap(storage)
  if (!(messageId in map)) return
  delete map[messageId]
  writeMap(storage, map) }
