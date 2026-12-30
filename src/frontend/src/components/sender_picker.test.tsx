import { act } from 'react'
import { afterEach, expect, test, vi } from 'vitest'
import { cleanup, render, waitFor, click } from '../test/render'
import { useMailStore } from '../store/mailStore'
import { queryClient } from '../api/queries'
import SenderPicker from './sender_picker'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  useMailStore.setState({ view: { type: 'allInbox' }, senderId: undefined })
})

test('sender choices follow scope until explicit selection, never substitute another identity', async () => {
  const a = { id: 'a', available: true, email: 'one@example.org', is_default: true, recipient_addresses: ['alias@example.org'] }
  const b = { id: 'b', available: true, email: 'two@example.org' }
  const c = { id: 'c', available: false, email: 'disabled@example.org' }
  let rows = [a, b, c]
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify(rows), { headers: { 'Content-Type': 'application/json' } }))
  const { container } = await render(<SenderPicker />)
  const picker = () => container.querySelector('[aria-label="发件人"]')
  await waitFor(() => expect(picker()?.textContent).toContain(a.email))
  act(() => useMailStore.getState().setView({ type: 'account', accountId: b.id, email: b.email }))
  expect(picker()?.textContent).toContain(b.email)
  await click(picker())
  const choices = [...document.querySelectorAll('[role="option"]')]
  expect(choices.map(el => el.textContent)).toEqual([a.email, b.email])
  await click(choices[1])
  act(() => useMailStore.getState().setView({ type: 'allInbox' }))
  expect(picker()?.textContent).toContain(b.email)
  rows = [a, c]
  await act(() => queryClient.invalidateQueries({ queryKey: ['senders'] }))
  await waitFor(() => expect(picker()?.textContent).toContain('重新选择'))
})
