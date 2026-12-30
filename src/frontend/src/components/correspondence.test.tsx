import { afterEach, test, vi, expect } from 'vitest'
import { cleanup, click, render, waitFor } from '../test/render'
import { useMailStore } from '../store/mailStore'
import Correspondence from './correspondence'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  useMailStore.setState({ composePanel: null, composeSeed: undefined })
})

test('warn before exposing a primary address or sending to a different reply target', async () => {
  const draft = { to: 'destination@example.org', text: '> quoted', files: [] }
  vi.stubGlobal('fetch', async () => Response.json({
    draft, sender: 'main@example.org', missing: [], warn_identity: true, changed_target: true,
  }))
  const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValue(true)
  vi.stubGlobal('confirm', confirm)
  const { container } = await render(<Correspondence id="1" />)
  await click(container.querySelector('button'))
  expect(confirm.mock.calls[0][0]).toContain(draft.to)
  expect(confirm.mock.calls[0][0]).toContain('main@example.org')
  expect(useMailStore.getState().composeSeed).toBeUndefined()
  await click(container.querySelector('button'))
  expect(useMailStore.getState().composeSeed?.draft.text).toBe(draft.text)
})

test('a missing attachment needs explicit removal, conversation view never changes selection', async () => {
  vi.stubGlobal('fetch', async (url: string) => Response.json(url.endsWith('conversation') ?
    [{ id: '1', text: 'current' }, { id: '2', text: 'previous' }] :
    { draft: {}, missing: ['lost.pdf'] }))
  const confirm = vi.fn(() => false)
  vi.stubGlobal('confirm', confirm)
  const { container } = await render(<Correspondence id="1" />)
  const buttons = container.querySelectorAll('button')
  const before = useMailStore.getState().selectedKey
  await click(buttons[2])
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining('lost.pdf'))
  expect(useMailStore.getState().composeSeed).toBeUndefined()
  await click(buttons[3])
  await waitFor(() => expect(container.querySelectorAll('details')).toHaveLength(2))
  expect(container.querySelectorAll('details')[1].open).toBe(false)
  await click(buttons[3])
  expect(container.querySelectorAll('details')).toHaveLength(0)
  expect(useMailStore.getState().selectedKey).toBe(before)
})
