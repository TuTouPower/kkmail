// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { useMenu } from './useMenu'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let roots: Array<{ root: ReturnType<typeof createRoot>; el: HTMLElement }> = []

function Probe() {
  const { open, triggerRef, menuRef, toggle } = useMenu()
  return (
    <div>
      <button ref={triggerRef} aria-label="trigger" onClick={toggle}>open</button>
      {open && (
        <div role="menu" ref={menuRef}>
          <button role="menuitem">item</button>
        </div>
      )}
    </div>
  )
}

async function mount() {
  const el = document.createElement('div')
  document.body.appendChild(el)
  const root = createRoot(el)
  await act(async () => { root.render(<Probe />) })
  roots.push({ root, el })
  return el
}

afterEach(() => {
  for (const { root, el } of roots) {
    act(() => root.unmount())
    el.remove()
  }
  roots = []
})

function menu(el: HTMLElement) {
  return el.querySelector('[role=menu]')
}

function trigger(el: HTMLElement) {
  return el.querySelector('[aria-label=trigger]') as HTMLButtonElement
}

describe('useMenu', () => {
  it('toggles open and closed on repeated trigger clicks and restores focus', async () => {
    const el = await mount()
    const btn = trigger(el)
    await act(async () => { btn.click() })
    expect(menu(el)).not.toBeNull()
    await act(async () => { btn.click() })
    expect(menu(el)).toBeNull()
    expect(document.activeElement).toBe(btn)
  })

  it('does not treat the trigger as an outside pointer target', async () => {
    const el = await mount()
    const btn = trigger(el)
    await act(async () => { btn.click() })
    await act(async () => {
      btn.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    })
    expect(menu(el)).not.toBeNull()
  })

  it('closes on an outside pointerdown and on Escape', async () => {
    const el = await mount()
    const btn = trigger(el)
    await act(async () => { btn.click() })
    await act(async () => {
      document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    })
    expect(menu(el)).toBeNull()

    await act(async () => { btn.click() })
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    })
    expect(menu(el)).toBeNull()
    expect(document.activeElement).toBe(btn)
  })
})
