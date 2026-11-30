import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from 'react'

export interface PopoverPlacement {
  top: number
  left: number
  width?: number
  maxHeight: number
  placement: 'top' | 'bottom'
}

export interface PopoverLayoutOptions {
  gap?: number
  margin?: number
  maxHeight?: number
  matchAnchorWidth?: boolean
}

export interface PopoverAnchorRect {
  top: number
  left: number
  width: number
  bottom: number
}

export interface PopoverSize {
  width: number
  height: number
}

export interface PopoverViewport {
  width: number
  height: number
}

const DEFAULT_LAYOUT: Required<PopoverLayoutOptions> = {
  gap: 4,
  margin: 8,
  maxHeight: 320,
  matchAnchorWidth: false,
}

export function computePopoverPlacement(
  anchor: PopoverAnchorRect,
  size: PopoverSize,
  viewport: PopoverViewport,
  options: PopoverLayoutOptions = {},
): PopoverPlacement {
  const gap = options.gap ?? DEFAULT_LAYOUT.gap
  const margin = options.margin ?? DEFAULT_LAYOUT.margin
  const maxHeight = options.maxHeight ?? DEFAULT_LAYOUT.maxHeight
  const matchAnchorWidth = options.matchAnchorWidth ?? DEFAULT_LAYOUT.matchAnchorWidth
  const width = matchAnchorWidth ? anchor.width : size.width
  const spaceBelow = viewport.height - anchor.bottom - gap - margin
  const spaceAbove = anchor.top - gap - margin
  const preferredHeight = Math.min(size.height, maxHeight)
  const placement: PopoverPlacement['placement'] =
    spaceBelow >= preferredHeight || spaceAbove <= spaceBelow ? 'bottom' : 'top'
  const available = Math.max(0, placement === 'bottom' ? spaceBelow : spaceAbove)
  const height = Math.min(size.height, maxHeight, available)
  const top = placement === 'bottom' ? anchor.bottom + gap : anchor.top - gap - height
  const maxLeft = Math.max(margin, viewport.width - width - margin)
  const left = Math.min(Math.max(anchor.left, margin), maxLeft)
  return {
    top,
    left,
    ...(matchAnchorWidth ? { width } : {}),
    maxHeight: Math.min(maxHeight, available),
    placement,
  }
}

export type PopoverInitialFocus = 'none' | 'first-menuitem'

export interface UsePopoverOptions extends PopoverLayoutOptions {
  initialFocus?: PopoverInitialFocus
}

export interface PopoverController<T extends HTMLElement = HTMLElement> {
  open: boolean
  anchorRef: RefObject<T | null>
  popoverRef: RefObject<HTMLDivElement | null>
  placement: PopoverPlacement | null
  portalTarget: HTMLElement | null
  show: () => void
  hide: (restoreFocus?: boolean) => void
  toggle: () => void
}

function measure(controller: {
  anchorRef: RefObject<HTMLElement | null>
  popoverRef: RefObject<HTMLDivElement | null>
}, options: PopoverLayoutOptions): PopoverPlacement | null {
  const anchor = controller.anchorRef.current
  const popover = controller.popoverRef.current
  if (!anchor || !popover) return null
  const rect = anchor.getBoundingClientRect()
  return computePopoverPlacement(
    { top: rect.top, left: rect.left, width: rect.width, bottom: rect.bottom },
    { width: popover.offsetWidth, height: popover.scrollHeight },
    {
      width: document.documentElement.clientWidth || window.innerWidth,
      height: document.documentElement.clientHeight || window.innerHeight,
    },
    options,
  )
}

function samePlacement(a: PopoverPlacement | null, b: PopoverPlacement | null): boolean {
  if (!a || !b) return a === b
  return a.top === b.top && a.left === b.left && a.width === b.width &&
    a.maxHeight === b.maxHeight && a.placement === b.placement
}

/**
 * Single popover state machine shared by Select, Combobox and the reader
 * image menu: toggle, outside-pointer dismissal, Escape capture, focus
 * restoration and viewport-aware fixed placement. The surface is rendered by
 * PopoverSurface so scroll containers cannot clip it.
 */
export function usePopover<T extends HTMLElement = HTMLElement>(options: UsePopoverOptions = {}): PopoverController<T> {
  const { initialFocus = 'none', gap, margin, maxHeight, matchAnchorWidth } = options
  const [open, setOpen] = useState(false)
  const [placement, setPlacement] = useState<PopoverPlacement | null>(null)
  const [portalTarget, setPortalTarget] = useState<HTMLElement | null>(null)
  const anchorRef = useRef<T | null>(null)
  const popoverRef = useRef<HTMLDivElement | null>(null)

  const hide = useCallback((restoreFocus = true) => {
    setOpen(false)
    setPlacement(null)
    if (restoreFocus) anchorRef.current?.focus()
  }, [])

  const show = useCallback(() => {
    const anchor = anchorRef.current
    setPortalTarget(anchor?.closest<HTMLElement>('dialog[open]') ?? document.body)
    setOpen(true)
  }, [])

  const toggle = useCallback(() => {
    if (open) hide(true)
    else show()
  }, [open, hide, show])

  useEffect(() => {
    if (!open) return
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node
      if (popoverRef.current?.contains(target) || anchorRef.current?.contains(target)) return
      hide(false)
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      hide(true)
    }
    document.addEventListener('pointerdown', onPointerDown, true)
    document.addEventListener('keydown', onKeyDown, true)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true)
      document.removeEventListener('keydown', onKeyDown, true)
    }
  }, [open, hide])

  useLayoutEffect(() => {
    if (!open) return
    const controller = { anchorRef, popoverRef }
    const layout = { gap, margin, maxHeight, matchAnchorWidth }
    const update = () => {
      const next = measure(controller, layout)
      if (!next) return
      setPlacement(current => (samePlacement(current, next) ? current : next))
    }
    update()
    window.addEventListener('resize', update)
    window.addEventListener('scroll', update, true)
    return () => {
      window.removeEventListener('resize', update)
      window.removeEventListener('scroll', update, true)
    }
  }, [open, gap, margin, maxHeight, matchAnchorWidth])

  useEffect(() => {
    if (!open || initialFocus !== 'first-menuitem') return
    const frame = requestAnimationFrame(() => {
      popoverRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    })
    return () => cancelAnimationFrame(frame)
  }, [open, initialFocus])

  return { open, anchorRef, popoverRef, placement, portalTarget, show, hide, toggle }
}
