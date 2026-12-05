// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  clientTimeoutMs,
  MAX_TRANSLATION_BATCHES,
  planServerTranslation,
  restoreServerTranslations,
  SERVER_NOT_CONFIGURED_MESSAGE,
  TRANSLATION_TOTAL_BUDGET_MS,
  translateSegments,
  TranslationNotConfiguredError,
  TranslationRequestError,
  translationTotalBudgetMs,
} from './translationProvider'
import { __resetCsrfForTests } from '../api/client'

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

let limits = { max_segments: 500, max_chars: 20000, timeout_s: 30 }
let translateResponder: (segments: string[], signal?: AbortSignal) => Response | Promise<Response> = (segments) =>
  json({ translations: segments.map((segment) => `译:${segment}`), target_lang: 'zh-CN' })
const translateBodies: string[][] = []

beforeEach(() => {
  limits = { max_segments: 500, max_chars: 20000, timeout_s: 30 }
  translateBodies.length = 0
  translateResponder = (segments) => json({ translations: segments.map((segment) => `译:${segment}`), target_lang: 'zh-CN' })
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const u = String(url)
    if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
    if (u === '/api/mail/translation/limits') return json(limits)
    if (u.endsWith('/translate')) {
      const body = init.body ? JSON.parse(String(init.body)) as { segments: string[] } : { segments: [] }
      translateBodies.push(body.segments)
      return translateResponder(body.segments, init.signal ?? undefined)
    }
    return json({ detail: 'unexpected' }, 404)
  }))
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  __resetCsrfForTests()
})

function stubBrowser(availability = 'available') {
  vi.stubGlobal('Translator', {
    availability: vi.fn(async () => availability),
    create: vi.fn(async () => ({
      translate: vi.fn(async (text: string) => `本机:${text}`),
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
    stubBrowser()
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const outcome = await translateSegments(['Hello'], 'm-1', new AbortController().signal)
    expect(outcome.engine).toBe('browser')
    expect(outcome.translations).toEqual(['本机:Hello'])
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('falls back to the configured server when on-device is unavailable', async () => {
    stubBrowser('unavailable')
    const outcome = await translateSegments(['Hello'], 'm-1', new AbortController().signal)
    expect(outcome.engine).toBe('server')
    expect(outcome.translations).toEqual(['译:Hello'])
  })

  it('uses the server engine without touching the browser Translator', async () => {
    stubBrowser()
    const outcome = await translateSegments(['Hello'], 'm-1', new AbortController().signal, undefined, 'server')
    const TranslatorCtor = (globalThis as unknown as { Translator: { create: ReturnType<typeof vi.fn> } }).Translator
    expect(TranslatorCtor.create).not.toHaveBeenCalled()
    expect(outcome.engine).toBe('server')
    expect(outcome.translations).toEqual(['译:Hello'])
    expect(translateBodies).toEqual([['Hello']])
  })

  it('uses the browser-only engine when on-device succeeds and never posts', async () => {
    stubBrowser()
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    const outcome = await translateSegments(['Hello'], 'm-1', new AbortController().signal, undefined, 'browser')
    expect(outcome.engine).toBe('browser')
    expect(outcome.translations).toEqual(['本机:Hello'])
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('reports a server-specific message when server-only is not configured', async () => {
    translateResponder = () => json({ detail: 'translation service is not configured' }, 503)
    await expect(
      translateSegments(['Hello'], 'm-1', new AbortController().signal, undefined, 'server'),
    ).rejects.toThrow(SERVER_NOT_CONFIGURED_MESSAGE)
  })

  it('fails without a server request when the browser-only engine is unavailable', async () => {
    stubBrowser('unavailable')
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    await expect(
      translateSegments(['Hello'], 'm-1', new AbortController().signal, undefined, 'browser'),
    ).rejects.toMatchObject({ kind: 'unavailable', message: expect.stringContaining('翻译引擎') })
    expect(fetchSpy).not.toHaveBeenCalled()
    expect(translateBodies).toHaveLength(0)
  })

  it('falls back to the server for Latin text when the detector is not available', async () => {
    vi.stubGlobal('Translator', { availability: vi.fn(async () => 'available'), create: vi.fn() })
    vi.stubGlobal('LanguageDetector', { availability: vi.fn(async () => 'downloadable'), create: vi.fn() })
    const outcome = await translateSegments(['Bonjour le monde'], 'm-1', new AbortController().signal)
    const TranslatorCtor = (globalThis as unknown as { Translator: { create: ReturnType<typeof vi.fn> } }).Translator
    expect(TranslatorCtor.create).not.toHaveBeenCalled()
    expect(outcome.engine).toBe('server')
    expect(outcome.translations).toEqual(['译:Bonjour le monde'])
  })

  it('chunks by the effective server limits, skips blank segments and restores split gaps', async () => {
    limits = { max_segments: 2, max_chars: 8, timeout_s: 30 }
    const outcome = await translateSegments(
      ['abcd efgh', 'ij', '  ', 'klmnopqr'],
      'm-1',
      new AbortController().signal,
    )

    expect(outcome.translations).toEqual(['译:abcd 译:efgh', '译:ij', '  ', '译:klmnopqr'])
    expect(translateBodies).toEqual([['abcd', 'efgh'], ['ij'], ['klmnopqr']])
    for (const batch of translateBodies) {
      expect(batch.length).toBeLessThanOrEqual(2)
      expect(batch.reduce((sum, segment) => sum + Array.from(segment).length, 0)).toBeLessThanOrEqual(8)
    }
  })

  it('batches more than the segment limit into multiple requests', async () => {
    limits = { max_segments: 2, max_chars: 20000, timeout_s: 30 }
    const outcome = await translateSegments(['a', 'b', 'c', 'd', 'e'], 'm-1', new AbortController().signal)
    expect(outcome.translations).toEqual(['译:a', '译:b', '译:c', '译:d', '译:e'])
    expect(translateBodies).toHaveLength(3)
  })

  it('accepts an exact code-point boundary and splits one character over it', async () => {
    limits = { max_segments: 500, max_chars: 2, timeout_s: 30 }
    const exact = await translateSegments(['😀😀'], 'm-1', new AbortController().signal)
    expect(exact.translations).toEqual(['译:😀😀'])
    expect(translateBodies).toEqual([['😀😀']])

    translateBodies.length = 0
    const oversize = await translateSegments(['😀😀😀'], 'm-1', new AbortController().signal)
    expect(oversize.translations).toEqual(['译:😀😀译:😀'])
    expect(translateBodies.flat().every((segment) => Array.from(segment).length <= 2)).toBe(true)
  })

  it('does not partially resolve when the caller aborts between batches', async () => {
    limits = { max_segments: 1, max_chars: 20000, timeout_s: 30 }
    const controller = new AbortController()
    translateResponder = (segments) => {
      controller.abort()
      return json({ translations: segments.map((segment) => `译:${segment}`), target_lang: 'zh-CN' })
    }
    await expect(translateSegments(['a', 'b'], 'm-1', controller.signal)).rejects.toBeDefined()
    expect(controller.signal.aborted).toBe(true)
    expect(translateBodies).toHaveLength(1)
  })

  it('classifies a 503 server response as not-configured', async () => {
    stubBrowser('unavailable')
    translateResponder = () => json({ detail: 'translation service is not configured' }, 503)
    await expect(translateSegments(['Hello'], 'm-1', new AbortController().signal)).rejects.toBeInstanceOf(TranslationNotConfiguredError)
  })

  it('rejects a body beyond the bounded server batch fan-out with an input error', async () => {
    limits = { max_segments: 1, max_chars: 20000, timeout_s: 30 }
    const segments = Array.from({ length: MAX_TRANSLATION_BATCHES + 1 }, (_, index) => `s${index}`)
    await expect(translateSegments(segments, 'm-1', new AbortController().signal)).rejects.toMatchObject({
      kind: 'input_limit',
    })
    expect(translateBodies).toHaveLength(0)
  })

  it('cancels remaining batches when the whole-operation budget is exhausted', async () => {
    const nowSpy = vi.spyOn(Date, 'now')
    let now = 0
    nowSpy.mockImplementation(() => now)
    try {
      limits = { max_segments: 1, max_chars: 20000, timeout_s: 30 }
      translateResponder = (segments) => {
        now += TRANSLATION_TOTAL_BUDGET_MS
        return json({ translations: segments.map((segment) => `译:${segment}`), target_lang: 'zh-CN' })
      }
      await expect(translateSegments(['a', 'b'], 'm-1', new AbortController().signal)).rejects.toMatchObject({
        kind: 'timeout',
      })
      expect(translateBodies).toHaveLength(1)
    } finally {
      nowSpy.mockRestore()
    }
  })

  it('protects URLs and verification codes before splitting a long segment', async () => {
    limits = { max_segments: 500, max_chars: 10, timeout_s: 30 }
    const text = 'see https://example.test/path and code 123456 now'
    const outcome = await translateSegments([text], 'm-1', new AbortController().signal)

    expect(JSON.stringify(translateBodies)).not.toContain('https://example.test')
    expect(JSON.stringify(translateBodies)).toContain('{{KK0}}')
    expect(translateBodies.flat().join('')).toContain('{{KK1}}')
    expect(outcome.translations[0]).toContain('https://example.test/path')
    expect(outcome.translations[0]).toContain('123456')
  })

  it('classifies 422 and 502 as explicit failure kinds', async () => {
    stubBrowser('unavailable')
    translateResponder = () => json({ detail: 'too many translation segments' }, 422)
    await expect(translateSegments(['Hello'], 'm-1', new AbortController().signal)).rejects.toMatchObject({
      kind: 'input_limit',
    })

    translateResponder = () => json({ detail: 'translation service is unreachable' }, 502)
    await expect(translateSegments(['Hello'], 'm-1', new AbortController().signal)).rejects.toMatchObject({
      kind: 'unavailable',
    })
  })

  it('waits longer than the configured server timeout so the client never aborts first', () => {
    expect(clientTimeoutMs(600)).toBe(605_000)
    expect(clientTimeoutMs(30)).toBe(35_000)
    expect(clientTimeoutMs(600)).toBeGreaterThan(600_000)
    expect(translationTotalBudgetMs(600)).toBeGreaterThanOrEqual(605_000)
    expect(translationTotalBudgetMs(30)).toBe(TRANSLATION_TOTAL_BUDGET_MS)
  })

  it('does not use the old 30s client default and classifies a client timeout explicitly', async () => {
    vi.useFakeTimers()
    try {
      limits = { max_segments: 500, max_chars: 20000, timeout_s: 30 }
      translateResponder = (_segments, signal) => new Promise<Response>((_resolve, reject) => {
        signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
      })
      let settled = false
      const outcome = translateSegments(['Hello'], 'm-1', new AbortController().signal).then(
        (value) => { settled = true; return { value, error: null } },
        (error) => { settled = true; return { value: null, error } },
      )
      await vi.advanceTimersByTimeAsync(0)
      await vi.advanceTimersByTimeAsync(31_000)
      expect(translateBodies).toHaveLength(1)
      expect(settled).toBe(false)
      await vi.advanceTimersByTimeAsync(5_000)
      const result = await outcome
      expect(result.error).toMatchObject({ kind: 'timeout' })
    } finally {
      vi.useRealTimers()
    }
  })

  it('accepts a server response that arrives near the configured timeout', async () => {
    vi.useFakeTimers()
    try {
      limits = { max_segments: 500, max_chars: 20000, timeout_s: 30 }
      translateResponder = (segments) => new Promise<Response>((resolve) => {
        setTimeout(() => resolve(json({ translations: segments.map(() => '慢响应'), target_lang: 'zh-CN' })), 31_000)
      })
      const outcome = translateSegments(['Hello'], 'm-1', new AbortController().signal)
      await vi.advanceTimersByTimeAsync(31_000)
      await expect(outcome).resolves.toMatchObject({ translations: ['慢响应'], engine: 'server' })
    } finally {
      vi.useRealTimers()
    }
  })

  it('does not resolve with completed batches when a later batch fails', async () => {
    limits = { max_segments: 1, max_chars: 20000, timeout_s: 30 }
    let calls = 0
    translateResponder = (segments) => {
      calls += 1
      if (calls === 1) return json({ translations: segments.map((segment) => `译:${segment}`), target_lang: 'zh-CN' })
      return json({ detail: 'translation service is unreachable' }, 502)
    }
    await expect(translateSegments(['a', 'b'], 'm-1', new AbortController().signal)).rejects.toMatchObject({
      kind: 'unavailable',
    })
    expect(translateBodies).toHaveLength(2)
  })

  it('rejects a mismatched translation count without partial results', () => {
    const plan = planServerTranslation(['How are you'], 4, 500)
    expect(() => restoreServerTranslations(plan, ['one'])).toThrow(TranslationRequestError)
  })

  it('t114 AC-004: surfaces distinguishable blocked error on 403 private-target rejection from limits or translate', async () => {
    stubBrowser('unavailable')
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const u = String(url)
      if (u === '/api/auth/me') return json({ csrf_token: 'tok' })
      if (u === '/api/mail/translation/limits') {
        return json({ detail: { code: 'translation_private_target_blocked', error: '私有端点已被阻止，请开启允许私有/回环端点' } }, 403)
      }
      return json({ detail: 'unexpected' }, 404)
    }))
    await expect(translateSegments(['Hello'], 'm-1', new AbortController().signal)).rejects.toMatchObject({
      kind: 'unavailable',
      message: '私有端点已被阻止，请开启允许私有/回环端点',
    })
  })
})

