// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { translateSegments, TranslationNotConfiguredError } from './translationProvider'
import { __resetCsrfForTests } from '../api/client'

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

let translateResponder: () => Response = () => json({ translations: ['服务端译文'], target_lang: 'zh-CN' })

beforeEach(() => {
  translateResponder = () => json({ translations: ['服务端译文'], target_lang: 'zh-CN' })
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const u = String(url)
    if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
    if (u.endsWith('/translate')) return translateResponder()
    return json({ detail: 'unexpected' }, 404)
  }))
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  __resetCsrfForTests()
})

function stubBrowser(result: string[] | null, availability = 'available') {
  vi.stubGlobal('Translator', {
    availability: vi.fn(async () => availability),
    create: vi.fn(async () => ({
      translate: vi.fn(async (text: string) => (result ? result[0] ?? text : text)),
      destroy: vi.fn(),
    })),
  })
  vi.stubGlobal('LanguageDetector', {
    availability: vi.fn(async () => 'available'),
    create: vi.fn(async () => ({
      detect: vi.fn(async () => [{ detectedLanguage: 'en', confidence: 0.99 }]),
      destroy: vi.fn(),
    })),
  })
}

describe('translationProvider', () => {
  it('uses the browser engine and never posts to the server when on-device succeeds', async () => {
    stubBrowser(['本机译文'])
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const outcome = await translateSegments(['Hello'], 'm-1', new AbortController().signal)
    expect(outcome.engine).toBe('browser')
    expect(outcome.translations).toEqual(['本机译文'])
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('falls back to the configured server when on-device is unavailable', async () => {
    stubBrowser(null, 'unavailable')
    const outcome = await translateSegments(['Hello'], 'm-1', new AbortController().signal)
    expect(outcome.engine).toBe('server')
    expect(outcome.translations).toEqual(['服务端译文'])
  })

  it('classifies a 503 server response as not-configured', async () => {
    stubBrowser(null, 'unavailable')
    translateResponder = () => json({ detail: 'translation service is not configured' }, 503)
    await expect(translateSegments(['Hello'], 'm-1', new AbortController().signal)).rejects.toBeInstanceOf(TranslationNotConfiguredError)
  })
})
