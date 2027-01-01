// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { api, UNAUTHORIZED_EVENT } from './api/client'
import { queryClient, queryKeys } from './api/queries'
import { cleanup, click, render, waitFor } from './test/render'

vi.mock('./components/Sidebar', () => ({ default: () => <div>sidebar</div> }))
vi.mock('./components/MessageList', () => ({ default: () => <div>list</div> }))
vi.mock('./components/MessageReader', () => ({ default: () => <div>reader</div> }))
vi.mock('./components/SettingsModal', () => ({ default: () => <div>settings</div> }))
vi.mock('./components/UiReferenceOverlay', () => ({ default: () => null }))
vi.mock('./hooks/useMailCoreRealtime', () => ({ useMailCoreRealtime: () => {} }))
vi.mock('./components/LoginPage', () => ({
  default: ({ onSuccess }: { onSuccess: () => void }) => (
    <button type="button" onClick={onSuccess}>signin</button>
  ),
}))

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('verification session cache', () => {
  it('clears cached verification pages on unauthorized and login transitions', async () => {
    vi.spyOn(api, 'checkSession').mockResolvedValue(true)
    const cached = { pages: [{ items: [{ id: 'a' }], indexing: false }], pageParams: [''] }
    queryClient.setQueryData(queryKeys.verificationCodes, cached)
    const { container } = await render(<App />)
    await waitFor(() => expect(container.textContent).toContain('sidebar'))
    expect(queryClient.getQueryData(queryKeys.verificationCodes)).toBeDefined()

    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    await waitFor(() => expect(container.textContent).toContain('signin'))
    expect(queryClient.getQueryData(queryKeys.verificationCodes)).toBeUndefined()

    queryClient.setQueryData(queryKeys.verificationCodes, cached)
    await click(container.querySelector('button'))
    await waitFor(() => expect(container.textContent).toContain('sidebar'))
    expect(queryClient.getQueryData(queryKeys.verificationCodes)).toBeUndefined()
  })
})
