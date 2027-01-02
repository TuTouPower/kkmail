import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react'

export interface DismissLayerOptions {
  open: boolean
  surfaceRef: RefObject<HTMLElement | null>
  /** Trigger or container elements that belong to the layer and never dismiss it. */
  anchorRefs?: ReadonlyArray<RefObject<HTMLElement | null>>
  /** Called on a pointerdown outside every owned surface. */
  onDismiss: (target: EventTarget | null) => void
  /** Called on Escape while this layer is the top-most registered layer. */
  onEscape?: () => void
  /**
   * Custom pointerdown handling executed before dismissal. Return true when the
   * layer handled the event itself (deferred navigation, nested trigger, ...).
   */
  onPointerDown?: (event: PointerEvent) => boolean
  /** Pointer targets that must not dismiss the layer. */
  shouldIgnorePointer?: (target: EventTarget | null) => boolean
}

const layerStack: symbol[] = []

function containsNode(ref: RefObject<HTMLElement | null> | null | undefined, target: EventTarget | null): boolean {
  if (!ref?.current || !(target instanceof Node)) return false
  return ref.current.contains(target)
}

/**
 * Single dismiss-layer primitive shared by `usePopover` and every sidebar
 * overlay. Layers form a stack: only the top-most layer reacts to Escape, so
 * closing an inner popover never cascades into the enclosing settings dialog.
 */
export function useDismissLayer({
  open,
  surfaceRef,
  anchorRefs = [],
  onDismiss,
  onEscape,
  onPointerDown,
  shouldIgnorePointer,
}: DismissLayerOptions) {
  const idRef = useRef<symbol>(Symbol('dismiss-layer'))
  const latestRef = useRef({ surfaceRef, onDismiss, onEscape, onPointerDown, shouldIgnorePointer, anchorRefs })
  useLayoutEffect(() => {
    latestRef.current = { surfaceRef, onDismiss, onEscape, onPointerDown, shouldIgnorePointer, anchorRefs }
  })

  useEffect(() => {
    if (!open) return
    const id = idRef.current
    layerStack.push(id)
    const isTop = () => layerStack[layerStack.length - 1] === id
    const handlePointerDown = (event: PointerEvent) => {
      const current = latestRef.current
      if (containsNode(current.surfaceRef, event.target)) return
      for (const anchor of current.anchorRefs) {
        if (containsNode(anchor, event.target)) return
      }
      if (current.onPointerDown?.(event)) return
      if (current.shouldIgnorePointer?.(event.target)) return
      current.onDismiss(event.target)
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || !isTop()) return
      const onEscapeHandler = latestRef.current.onEscape
      if (!onEscapeHandler) return
      event.preventDefault()
      event.stopPropagation()
      onEscapeHandler()
    }
    // Pointer events inside a sandboxed iframe never reach the parent window.
    // When focus moves into such an iframe the window blurs and the iframe
    // becomes the active element, so treat that as an outside dismissal too.
    const handleWindowBlur = () => {
      const active = document.activeElement
      if (active instanceof HTMLIFrameElement && active.isConnected) {
        latestRef.current.onDismiss(active)
      }
    }
    window.addEventListener('pointerdown', handlePointerDown, true)
    window.addEventListener('keydown', handleKeyDown, true)
    window.addEventListener('blur', handleWindowBlur)
    return () => {
      window.removeEventListener('pointerdown', handlePointerDown, true)
      window.removeEventListener('keydown', handleKeyDown, true)
      window.removeEventListener('blur', handleWindowBlur)
      const index = layerStack.lastIndexOf(id)
      if (index >= 0) layerStack.splice(index, 1)
    }
  }, [open, surfaceRef])
}
