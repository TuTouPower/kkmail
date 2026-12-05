import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  bodyFingerprint,
  readTranslationCache,
  removeTranslationCache,
  TRANSLATION_CACHE_KEY,
  TRANSLATION_CACHE_MAX_CHARS,
  TRANSLATION_CACHE_MAX_ENTRIES,
  writeTranslationCache,
} from './translationCache'

function stored(): Record<string, unknown> {
  return JSON.parse(localStorage.getItem(TRANSLATION_CACHE_KEY) || '{}')
}

describe('translationCache', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('round-trips a translation per message and keeps messages isolated (t119 AC-001)', () => {
    const fingerprint = bodyFingerprint('hello', 'text')
    writeTranslationCache('m-1', fingerprint, { translatedBody: '你好', targetLang: 'zh-CN', engine: 'server' })

    expect(readTranslationCache('m-1', fingerprint)).toEqual({
      translatedBody: '你好',
      targetLang: 'zh-CN',
      engine: 'server',
    })
    expect(readTranslationCache('m-2', fingerprint)).toBeNull()
  })

  it('removes an entry when the body fingerprint no longer matches (t119 AC-003)', () => {
    writeTranslationCache('m-1', bodyFingerprint('old', 'text'), { translatedBody: '旧译文', targetLang: 'zh-CN', engine: 'browser' })

    expect(readTranslationCache('m-1', bodyFingerprint('new', 'text'))).toBeNull()
    expect(stored()['m-1']).toBeUndefined()
  })

  it('treats a changed body type as a different fingerprint', () => {
    writeTranslationCache('m-1', bodyFingerprint('same', 'text'), { translatedBody: '译文', targetLang: 'zh-CN', engine: 'server' })

    expect(readTranslationCache('m-1', bodyFingerprint('same', 'html'))).toBeNull()
  })

  it('evicts the oldest entry by count (t119 AC-006)', () => {
    let now = 1_000
    vi.spyOn(Date, 'now').mockImplementation(() => now++)

    for (let index = 0; index <= TRANSLATION_CACHE_MAX_ENTRIES; index += 1) {
      writeTranslationCache(`m-${index}`, 'fp', { translatedBody: `译文${index}`, targetLang: 'zh-CN', engine: 'server' })
    }

    const map = stored()
    expect(Object.keys(map)).toHaveLength(TRANSLATION_CACHE_MAX_ENTRIES)
    expect(map['m-0']).toBeUndefined()
    expect(map[`m-${TRANSLATION_CACHE_MAX_ENTRIES}`]).toBeDefined()
  })

  it('evicts the oldest entry by total character budget (t119 AC-006)', () => {
    let now = 1_000
    vi.spyOn(Date, 'now').mockImplementation(() => now++)
    const half = 'x'.repeat(Math.ceil(TRANSLATION_CACHE_MAX_CHARS * 0.6))

    writeTranslationCache('m-1', 'fp', { translatedBody: half, targetLang: 'zh-CN', engine: 'server' })
    writeTranslationCache('m-2', 'fp', { translatedBody: half, targetLang: 'zh-CN', engine: 'server' })

    const map = stored()
    expect(map['m-1']).toBeUndefined()
    expect(map['m-2']).toBeDefined()
  })

  it('degrades silently when localStorage rejects writes (t119 AC-005)', () => {
    const original = Storage.prototype.setItem
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, key: string, value: string) {
      if (key === TRANSLATION_CACHE_KEY) throw new Error('quota exceeded')
      return original.call(this, key, value)
    })

    expect(() => writeTranslationCache('m-1', 'fp', { translatedBody: '译文', targetLang: 'zh-CN', engine: 'server' })).not.toThrow()
    expect(readTranslationCache('m-1', 'fp')).toBeNull()
  })

  it('degrades silently when localStorage rejects reads (t119 AC-005)', () => {
    const original = Storage.prototype.getItem
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(function (this: Storage, key: string) {
      if (key === TRANSLATION_CACHE_KEY) throw new Error('access denied')
      return original.call(this, key)
    })

    expect(readTranslationCache('m-1', 'fp')).toBeNull()
  })

  it('returns null when reading corrupt cache data', () => {
    localStorage.setItem(TRANSLATION_CACHE_KEY, '{not json')
    expect(readTranslationCache('m-1', 'fp')).toBeNull()
  })

  it('removes a single entry without touching others', () => {
    writeTranslationCache('m-1', 'fp', { translatedBody: '一', targetLang: 'zh-CN', engine: 'server' })
    writeTranslationCache('m-2', 'fp', { translatedBody: '二', targetLang: 'zh-CN', engine: 'server' })

    removeTranslationCache('m-1')

    expect(readTranslationCache('m-1', 'fp')).toBeNull()
    expect(readTranslationCache('m-2', 'fp')?.translatedBody).toBe('二')
  })
})
