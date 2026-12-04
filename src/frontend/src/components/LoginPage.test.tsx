// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import LoginPage from './LoginPage'
import { api } from '../api/client'
import { cleanup, click, render, typeInto, waitFor } from '../test/render'

describe('<LoginPage />', () => {
  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  // t116 replacement note: the previous two tests asserted the removed login
  // subtitle ('多账号邮箱 · mail-core', #40) and bottom environment/env-var hint
  // ('MAIL_CORE_LOGIN_PASSWORD' / '初始密码对话框', #41). Per user approval on p123,
  // LoginPage renders only the brand title, password field, and submit button
  // across both web and desktop shells.
  it('t116 AC-003: renders clean login form without mail-core subtitle or environment hints in web and desktop modes (#40, #41)', async () => {
    delete (window as unknown as { kkmailDesktop?: unknown }).kkmailDesktop
    const { container: webContainer } = await render(<LoginPage onSuccess={() => {}} />)
    const webText = webContainer.textContent || ''
    expect(webContainer.querySelector('[data-ui="LG01"]')?.textContent).toBe('kkmail')
    expect(webText).toContain('登录密码')
    expect(webText).not.toContain('mail-core')
    expect(webText).not.toContain('多账号邮箱')
    expect(webText).not.toContain('MAIL_CORE_LOGIN_PASSWORD')
    expect(webText).not.toContain('初始密码对话框')
    cleanup()

    ;(window as unknown as { kkmailDesktop?: unknown }).kkmailDesktop = { platform: 'darwin' }
    const { container: desktopContainer } = await render(<LoginPage onSuccess={() => {}} />)
    const desktopText = desktopContainer.textContent || ''
    expect(desktopContainer.querySelector('[data-ui="LG01"]')?.textContent).toBe('kkmail')
    expect(desktopText).not.toContain('mail-core')
    expect(desktopText).not.toContain('初始密码对话框')
    expect(desktopText).not.toContain('MAIL_CORE_LOGIN_PASSWORD')
  })

  it('submits the entered password and calls onSuccess after api.login resolves', async () => {
    const login = vi.spyOn(api, 'login').mockResolvedValue()
    const onSuccess = vi.fn()
    const { container } = await render(<LoginPage onSuccess={onSuccess} />)
    const password = container.querySelector<HTMLInputElement>('#login-password')
    const submit = container.querySelector<HTMLButtonElement>('button[type="submit"]')

    await typeInto(password, 'correct horse battery staple')
    await click(submit)
    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1))

    expect(login).toHaveBeenCalledWith('correct horse battery staple')
  })

  it('shows the server message when api.login rejects', async () => {
    vi.spyOn(api, 'login').mockRejectedValue({ status: 401, message: '密码错误' })
    const { container } = await render(<LoginPage onSuccess={() => {}} />)
    const password = container.querySelector<HTMLInputElement>('#login-password')
    const submit = container.querySelector<HTMLButtonElement>('button[type="submit"]')

    await typeInto(password, 'wrong password')
    await click(submit)
    await waitFor(() => expect(container.querySelector('[role="alert"]')?.textContent).toBe('密码错误'))
  })

  it('ignores a second form submit while a login is in flight (Enter re-submit bypasses the disabled button)', async () => {
    let resolveLogin!: () => void
    const login = vi.spyOn(api, 'login').mockImplementation(
      () => new Promise<void>((resolve) => { resolveLogin = resolve }),
    )
    const onSuccess = vi.fn()
    const { container } = await render(<LoginPage onSuccess={onSuccess} />)
    const password = container.querySelector<HTMLInputElement>('#login-password')
    const form = container.querySelector('form')

    await typeInto(password, 'correct horse battery staple')
    await act(async () => { form?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })) })
    await act(async () => { form?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })) })

    expect(login).toHaveBeenCalledTimes(1)
    resolveLogin()
    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1))
  })

  it('disables submit while loading and ignores a second click', async () => {
    let resolveLogin!: () => void
    const login = vi.spyOn(api, 'login').mockImplementation(
      () => new Promise<void>((resolve) => { resolveLogin = resolve }),
    )
    const onSuccess = vi.fn()
    const { container } = await render(<LoginPage onSuccess={onSuccess} />)
    const password = container.querySelector<HTMLInputElement>('#login-password')
    const submit = container.querySelector<HTMLButtonElement>('button[type="submit"]')

    await typeInto(password, 'correct horse battery staple')
    await click(submit)
    expect(submit?.disabled).toBe(true)
    await click(submit)

    expect(login).toHaveBeenCalledTimes(1)
    resolveLogin()
    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1))
  })
})
