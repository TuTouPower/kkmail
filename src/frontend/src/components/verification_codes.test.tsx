import { afterEach, expect, test, vi } from 'vitest'
import { click, cleanup, render, waitFor } from '../test/render'
import { CodeButtons } from './verification_codes'
import { useMailStore } from '../store/mailStore'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

test('hidden multiple candidates require an explicit choice and preserve leading zeroes', async () => {
  const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('denied'))
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  useMailStore.setState({ hideCodes: true })
  const { container } = await render(<CodeButtons codes={['123456','001234']} />)
  expect(writeText).not.toHaveBeenCalled()
  expect(container.textContent).not.toContain('001234')
  await click(container.querySelectorAll('button')[1])
  expect(writeText).toHaveBeenCalledWith('001234')
  await waitFor(() => expect(container.textContent).toContain('已复制'))
  await click(container.querySelector('button'))
  await waitFor(() => expect(container.textContent).toContain('复制失败'))
  expect(container.textContent).not.toContain('123456')
})

test('hideCodes preference is mirrored locally for reload and backend sync controls authority', async () => {
  const key = 'mail-ui-storage'
  try {
    useMailStore.getState().setHideCodes(false)
    expect(useMailStore.getState().hideCodes).toBe(false)
    expect(JSON.parse(localStorage.getItem(key)!).state.hideCodes).toBe(false)
    localStorage.setItem(key, JSON.stringify({ version: 0, state: { theme: 'light', hideCodes: false } }))
    vi.resetModules()
    const { useMailStore: reloaded } = await import('../store/mailStore')
    expect(reloaded.getState()).toMatchObject({ theme: 'light', hideCodes: false })
    reloaded.getState().setHideCodes(true)
    expect(JSON.parse(localStorage.getItem(key)!).state.hideCodes).toBe(true)
  } finally {
    useMailStore.setState({ hideCodes: true })
    localStorage.removeItem(key)
  }
})
