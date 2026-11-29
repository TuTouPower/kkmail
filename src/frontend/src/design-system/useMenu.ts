import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from 'react'

/**
 * Shared interactive-menu primitive: toggle, Escape close, outside-pointer
 * dismissal and focus restoration. The trigger is explicitly guarded from the
 * outside-pointer handler so a second trigger click closes instead of
 * close-then-reopen flicker. Consumers own their own markup and styling.
 */
export interface MenuInteraction {
  open: boolean
  triggerRef: RefObject<HTMLButtonElement | null>
  menuRef: RefObject<HTMLDivElement | null>
  toggle: () => void
  close: (restoreFocus?: boolean) => void
}

export function useMenu(): MenuInteraction {
  const [open, setOpen] = useState(false)
  const triggerRef = useRef<HTMLButtonElement | null>(null)
  const menuRef = useRef<HTMLDivElement | null>(null)

  const close = useCallback((restoreFocus = true) => {
    setOpen(false)
    if (restoreFocus) triggerRef.current?.focus()
  }, [])

  const toggle = useCallback(() => {
    if (open) {
      close(true)
      return
    }
    setOpen(true)
    requestAnimationFrame(() => {
      menuRef.current?.querySelector<HTMLElement>('[role=menuitem]')?.focus()
    })
  }, [open, close])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      close(true)
    }
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node
      if (menuRef.current?.contains(target) || triggerRef.current?.contains(target)) return
      close(false)
    }
    document.addEventListener('keydown', onKeyDown, true)
    document.addEventListener('pointerdown', onPointerDown, true)
    return () => {
      document.removeEventListener('keydown', onKeyDown, true)
      document.removeEventListener('pointerdown', onPointerDown, true)
    }
  }, [open, close])

  return useMemo(() => ({ open, triggerRef, menuRef, toggle, close }), [open, toggle, close])
}
