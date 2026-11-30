// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { translateInBrowser } from './browserTranslation'

type DetectFn = (input: string) => Promise<Array<{ detectedLanguage: string; confidence: number }>>

function installBuiltInAi(
  availability: (options: { sourceLanguage: string; targetLanguage: string }) => Promise<string>,
  translate: (input: string) => Promise<string>,
  detect?: DetectFn,
) {
  const detections: string[] = []
  const translator = {
    translate: vi.fn(translate),
    destroy: vi.fn(),
  }
  const detector = {
    detect: vi.fn(async (input: string) => {
      detections.push(input)
      return detect ? detect(input) : [{ detectedLanguage: 'en', confidence: 0.99 }]
    }),
    destroy: vi.fn(),
  }
  vi.stubGlobal('Translator', {
    availability: vi.fn(availability),
    create: vi.fn(async (options?: { monitor?: (m: { addEventListener: (type: string, cb: (e: { loaded: number; total?: number }) => void) => void }) => void }) => {
      options?.monitor?.({
        addEventListener: (type, cb) => {
          if (type === 'downloadprogress') cb({ loaded: 0.4, total: 1 })
        },
      })
      return translator
    }),
  })
  vi.stubGlobal('LanguageDetector', {
    availability: vi.fn(async () => 'available'),
    create: vi.fn(async (options?: { monitor?: (m: { addEventListener: (type: string, cb: (e: { loaded: number; total?: number }) => void) => void }) => void }) => {
      options?.monitor?.({
        addEventListener: (type, cb) => { if (type === 'downloadprogress') cb({ loaded: 1, total: 1 }) },
      })
      return detector
    }),
  })
  return { translator, detector, detections }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('browserTranslation (t103 AC-004, AC-008)', () => {
  it('translates on-device with detected source language and never touches the network', async () => {
    const { translator, detector } = installBuiltInAi(
      async () => 'available',
      async (text) => `译:${text}`,
    )
    const fetchSpy = vi.spyOn(globalThis, 'fetch')

    const result = await translateInBrowser(['Hello', 'World'])

    expect(result).toEqual(['译:Hello', '译:World'])
    expect(detector.detect).toHaveBeenCalledTimes(1)
    expect(translator.translate).toHaveBeenCalledTimes(2)
    expect(translator.destroy).toHaveBeenCalled()
    expect(fetchSpy).not.toHaveBeenCalled()
    fetchSpy.mockRestore()
  })

  it('passes zh target and normalized source code to Translator', async () => {
    installBuiltInAi(
      async () => 'available',
      async (text) => text,
      async () => [{ detectedLanguage: 'fr-FR', confidence: 0.95 }],
    )
    const TranslatorCtor = (globalThis as unknown as { Translator: { availability: ReturnType<typeof vi.fn>; create: ReturnType<typeof vi.fn> } }).Translator
    await translateInBrowser(['Bonjour'])
    expect(TranslatorCtor.availability).toHaveBeenCalledWith({ sourceLanguage: 'fr', targetLanguage: 'zh' })
  })

  it('returns null for unavailable state, but triggers create() for downloadable/downloading', async () => {
    installBuiltInAi(async () => 'unavailable', async (text) => text)
    expect(await translateInBrowser(['Hello'])).toBeNull()
    vi.unstubAllGlobals()

    for (const state of ['downloadable', 'downloading'] as const) {
      const { translator } = installBuiltInAi(async () => state, async (text) => `译:${text}`)
      const result = await translateInBrowser(['Hello'])
      expect(result).toEqual(['译:Hello'])
      const TranslatorCtor = (globalThis as unknown as { Translator: { create: ReturnType<typeof vi.fn> } }).Translator
      expect(TranslatorCtor.create).toHaveBeenCalledTimes(1)
      expect(translator.translate).toHaveBeenCalledTimes(1)
      vi.unstubAllGlobals()
    }
  })

  it('reports download progress and triggers create() only when available or downloading', async () => {
    installBuiltInAi(async () => 'downloadable', async (text) => text)
    const progress: Array<{ loaded: number; total: number | null }> = []
    await translateInBrowser(['Hello'], (p) => progress.push(p))
    expect(progress.length).toBeGreaterThan(0)
    expect(progress[0].loaded).toBe(0.4)
  })

  it('creates the LanguageDetector with monitor when its model is downloadable', async () => {
    installBuiltInAi(async () => 'available', async (text) => `译:${text}`)
    const LD = (globalThis as unknown as { LanguageDetector: { availability: ReturnType<typeof vi.fn>; create: ReturnType<typeof vi.fn> } }).LanguageDetector
    LD.availability.mockResolvedValue('downloadable')
    const progress: Array<{ loaded: number; total: number | null }> = []
    const result = await translateInBrowser(['Hello'], (p) => progress.push(p))
    expect(result).toEqual(['译:Hello'])
    expect(LD.create).toHaveBeenCalledTimes(1)
    expect(progress.length).toBeGreaterThan(0)
  })

  it('returns null when the browser has no built-in AI APIs', async () => {
    vi.stubGlobal('Translator', undefined)
    vi.stubGlobal('LanguageDetector', undefined)
    expect(await translateInBrowser(['Hello'])).toBeNull()
  })

  it('returns null when on-device translation throws, so caller can fall back', async () => {
    installBuiltInAi(
      async () => 'available',
      async () => { throw new Error('model failed') },
    )
    expect(await translateInBrowser(['Hello'])).toBeNull()
  })

  it('falls back when availability never settles (hung browser API)', async () => {
    vi.useFakeTimers()
    try {
      vi.stubGlobal('Translator', {
        availability: vi.fn(() => new Promise(() => {})),
        create: vi.fn(),
      })
      vi.stubGlobal('LanguageDetector', {
        availability: vi.fn(async () => 'available'),
        create: vi.fn(async () => ({
          detect: vi.fn(async () => [{ detectedLanguage: 'en', confidence: 0.99 }]),
          destroy: vi.fn(),
        })),
      })
      const pending = translateInBrowser(['Hello'])
      await vi.advanceTimersByTimeAsync(9000)
      expect(await pending).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('normalizes traditional Chinese source codes', async () => {
    installBuiltInAi(
      async () => 'available',
      async (text) => text,
      async () => [{ detectedLanguage: 'zh-Hant', confidence: 0.9 }],
    )
    const TranslatorCtor = (globalThis as unknown as { Translator: { availability: ReturnType<typeof vi.fn> } }).Translator
    await translateInBrowser(['你好'])
    expect(TranslatorCtor.availability).toHaveBeenCalledWith({ sourceLanguage: 'zh-Hant', targetLanguage: 'zh' })
  })
})
