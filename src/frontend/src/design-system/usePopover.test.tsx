// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { PopoverSurface } from './PopoverSurface'
import { computePopoverPlacement, usePopover } from './usePopover'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let roots: Array<{ root: ReturnType<typeof createRoot>; el: HTMLElement }> = []

function Probe({ inDialog = false }: { inDialog?: boolean }) {
  const popover = usePopover<HTMLButtonElement>({ initialFocus: 'first-menuitem' })
  const { anchorRef } = popover
  return (
    <div>
      <button ref={anchorRef} aria-label="trigger" onClick={popover.toggle}>open</button>
      <PopoverSurface controller={popover} role="menu">
        <button role="menuitem">item</button>
      </PopoverSurface>
      {inDialog && <span data-testid="dialog-probe" />}
    </div>
  )
}

async function mount(inDialog = false) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const el = inDialog ? document.createElement('dialog') : host
  if (inDialog) {
    el.setAttribute('open', '')
    host.appendChild(el)
  }
  const root = createRoot(el)
  await act(async () => { root.render(<Probe inDialog={inDialog} />) })
  roots.push({ root, el })
  return el
}

afterEach(() => {
  for (const { root, el } of roots) {
    act(() => root.unmount())
    el.closest('dialog')?.remove()
    el.remove()
  }
  roots = []
})

function menu() {
  return document.querySelector('[role=menu]')
}

function trigger(el: HTMLElement) {
  return el.querySelector('[aria-label=trigger]') as HTMLButtonElement
}

describe('usePopover', () => {
  it('toggles on repeated trigger clicks, focuses the first item and restores the trigger', async () => {
    const el = await mount()
    const btn = trigger(el)
    await act(async () => { btn.click() })
    expect(menu()).not.toBeNull()
    await act(async () => { await new Promise((resolve) => requestAnimationFrame(resolve)) })
    expect(document.activeElement?.textContent).toBe('item')
    await act(async () => { btn.click() })
    expect(menu()).toBeNull()
    expect(document.activeElement).toBe(btn)
  })

  it('does not treat the trigger as an outside pointer target', async () => {
    const el = await mount()
    const btn = trigger(el)
    await act(async () => { btn.click() })
    await act(async () => {
      btn.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    })
    expect(menu()).not.toBeNull()
  })

  it('closes on an outside pointerdown without stealing focus', async () => {
    const el = await mount()
    const btn = trigger(el)
    await act(async () => { btn.click() })
    await act(async () => {
      document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    })
    expect(menu()).toBeNull()
    expect(document.activeElement).not.toBe(btn)
  })

  it('captures Escape, restores focus and stops the event from reaching outer handlers', async () => {
    const el = await mount(true)
    const btn = trigger(el)
    const outer = vi.fn()
    window.addEventListener('keydown', outer)
    try {
      await act(async () => { btn.click() })
      const event = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
      await act(async () => { btn.dispatchEvent(event) })
      expect(menu()).toBeNull()
      expect(document.activeElement).toBe(btn)
      expect(outer).not.toHaveBeenCalled()
      expect(event.defaultPrevented).toBe(true)
    } finally {
      window.removeEventListener('keydown', outer)
    }
  })

  it('portals into an open dialog so the surface stays above the top layer', async () => {
    const el = await mount(true)
    const btn = trigger(el)
    await act(async () => { btn.click() })
    const surface = menu()
    expect(surface?.parentElement).toBe(el)
  })

  it('closes only the top-most layer on Escape and then the next one', async () => {
    const first = await mount()
    const second = await mount()
    const firstBtn = trigger(first)
    const secondBtn = trigger(second)
    await act(async () => { firstBtn.click() })
    await act(async () => { secondBtn.click() })
    expect(document.querySelectorAll('[role=menu]')).toHaveLength(2)
    const escape = () => new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
    await act(async () => { window.dispatchEvent(escape()) })
    expect(document.querySelectorAll('[role=menu]')).toHaveLength(1)
    expect(document.activeElement).toBe(secondBtn)
    await act(async () => { window.dispatchEvent(escape()) })
    expect(document.querySelectorAll('[role=menu]')).toHaveLength(0)
    expect(document.activeElement).toBe(firstBtn)
  })

  it('closes when focus moves into an iframe after a pointer-free blur', async () => {
    const el = await mount()
    const iframe = document.createElement('iframe')
    document.body.appendChild(iframe)
    const btn = trigger(el)
    const descriptor = Object.getOwnPropertyDescriptor(document, 'activeElement')
    try {
      await act(async () => { btn.click() })
      expect(menu()).not.toBeNull()
      Object.defineProperty(document, 'activeElement', { configurable: true, get: () => iframe })
      await act(async () => { window.dispatchEvent(new Event('blur')) })
      expect(menu()).toBeNull()
    } finally {
      if (descriptor) Object.defineProperty(document, 'activeElement', descriptor)
      else delete (document as unknown as { activeElement?: Element }).activeElement
      iframe.remove()
    }
  })

  it('computes fixed placement, flips above a bottom row and clamps horizontally', () => {
    expect(computePopoverPlacement(
      { top: 100, left: 20, width: 160, bottom: 136 },
      { width: 160, height: 200 },
      { width: 800, height: 600 },
      { matchAnchorWidth: true },
    )).toEqual({ top: 140, left: 20, width: 160, maxHeight: 320, placement: 'bottom' })

    const flipped = computePopoverPlacement(
      { top: 500, left: 700, width: 160, bottom: 536 },
      { width: 180, height: 200 },
      { width: 800, height: 600 },
    )
    expect(flipped.placement).toBe('top')
    expect(flipped.top).toBe(296)
    expect(flipped.left).toBe(612)
    expect(flipped.width).toBeUndefined()

    const endAligned = computePopoverPlacement(
      { top: 100, left: 700, width: 36, bottom: 132 },
      { width: 180, height: 120 },
      { width: 800, height: 600 },
      { align: 'end' },
    )
    expect(endAligned.left).toBe(556)
  })
})
