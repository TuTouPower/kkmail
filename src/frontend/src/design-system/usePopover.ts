import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { useDismissLayer } from './useDismissLayer'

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
  /** Horizontal alignment against the anchor rect; defaults to start. */
  align?: 'start' | 'end'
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
  align: 'start',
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
  const align = options.align ?? DEFAULT_LAYOUT.align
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
  const preferredLeft = align === 'end' ? anchor.left + anchor.width - width : anchor.left
  const left = Math.min(Math.max(preferredLeft, margin), maxLeft)
  return {
    top,
    left,
    ...(matchAnchorWidth ? { width } : {}),
    maxHeight: Math.min(maxHeight, available),
    placement,
  }
}

export function computePopoverTransformOrigin(
  anchor: PopoverAnchorRect,
  placement: PopoverPlacement,
  popoverWidth: number,
  matchAnchorWidth = false,
): string {
  const originY = placement.placement === 'bottom' ? '0px' : '100%'
  if (matchAnchorWidth) {
    return `50% ${originY}`
  }
  const effectiveWidth = Math.max(placement.width ?? popoverWidth, 16)
  const anchorCenterX = anchor.left + anchor.width / 2 - placement.left
  const clampedOriginX = Math.round(Math.min(Math.max(anchorCenterX, 8), Math.max(8, effectiveWidth - 8)))
  return `${clampedOriginX}px ${originY}`
}

export type PopoverInitialFocus = 'none' | 'first-menuitem'

export interface UsePopoverOptions<T extends HTMLElement = HTMLElement> extends PopoverLayoutOptions {
  initialFocus?: PopoverInitialFocus
  /** Pointer-driven anchor (context menus) overriding the trigger element. */
  virtualAnchor?: PopoverAnchorRect | null
  /** Controlled visibility; when omitted the hook owns its open state. */
  open?: boolean
  onOpenChange?: (open: boolean) => void
  /** Resolve the portal container for the surface; defaults to the enclosing dialog or document.body. */
  resolvePortalTarget?: (anchor: T | null) => HTMLElement | null
}

export interface PopoverController<T extends HTMLElement = HTMLElement> {
  open: boolean
  anchorRef: RefObject<T | null>
  popoverRef: RefObject<HTMLDivElement | null>
  placement: PopoverPlacement | null
  transformOrigin: string
  portalTarget: HTMLElement | null
  show: () => void
  hide: (restoreFocus?: boolean) => void
  toggle: () => void
}

function measure(
  controller: {
    anchorRef: RefObject<HTMLElement | null>
    popoverRef: RefObject<HTMLDivElement | null>
  },
  options: PopoverLayoutOptions,
  virtualAnchor?: PopoverAnchorRect | null,
): { placement: PopoverPlacement; transformOrigin: string } | null {
  const popover = controller.popoverRef.current
  if (!popover) return null
  let anchorRect: PopoverAnchorRect
  if (virtualAnchor) {
    anchorRect = virtualAnchor
  } else {
    const anchor = controller.anchorRef.current
    if (!anchor) return null
    const rect = anchor.getBoundingClientRect()
    anchorRect = {
      top: rect.top,
      left: rect.left,
      width: rect.width,
      bottom: rect.bottom,
    }
  }
  const placement = computePopoverPlacement(
    anchorRect,
    { width: popover.offsetWidth, height: popover.scrollHeight },
    {
      width: document.documentElement.clientWidth || window.innerWidth,
      height: document.documentElement.clientHeight || window.innerHeight,
    },
    options,
  )
  const transformOrigin = computePopoverTransformOrigin(
    anchorRect,
    placement,
    popover.offsetWidth,
    Boolean(options.matchAnchorWidth),
  )
  return { placement, transformOrigin }
}

function samePlacement(a: PopoverPlacement | null, b: PopoverPlacement | null): boolean {
  if (!a || !b) return a === b
  return (
    a.top === b.top &&
    a.left === b.left &&
    a.width === b.width &&
    a.maxHeight === b.maxHeight &&
    a.placement === b.placement
  )
}

export function usePopover<T extends HTMLElement = HTMLElement>(
  options: UsePopoverOptions<T> = {},
): PopoverController<T> {
  const {
    initialFocus = 'none',
    gap,
    margin,
    maxHeight,
    matchAnchorWidth,
    align,
    virtualAnchor,
    open: controlledOpen,
    onOpenChange,
    resolvePortalTarget,
  } = options
  const [internalOpen, setInternalOpen] = useState(false)
  const [placement, setPlacement] = useState<PopoverPlacement | null>(null)
  const [transformOrigin, setTransformOrigin] = useState('50% 0px')
  const [portalTarget, setPortalTarget] = useState<HTMLElement | null>(null)
  const anchorRef = useRef<T | null>(null)
  const popoverRef = useRef<HTMLDivElement | null>(null)
  const open = controlledOpen ?? internalOpen
  const controlledRef = useRef(controlledOpen !== undefined)
  const onOpenChangeRef = useRef(onOpenChange)
  const resolvePortalTargetRef = useRef(resolvePortalTarget)
  useLayoutEffect(() => {
    controlledRef.current = controlledOpen !== undefined
    onOpenChangeRef.current = onOpenChange
    resolvePortalTargetRef.current = resolvePortalTarget
  })

  const setOpenState = useCallback((next: boolean) => {
    if (controlledRef.current) onOpenChangeRef.current?.(next)
    else setInternalOpen(next)
  }, [])

  const hide = useCallback((restoreFocus = true) => {
    setOpenState(false)
    setPlacement(null)
    if (restoreFocus) anchorRef.current?.focus()
  }, [setOpenState])

  const show = useCallback(() => {
    setOpenState(true)
  }, [setOpenState])

  const toggle = useCallback(() => {
    if (open) hide(true)
    else show()
  }, [open, hide, show])

  useDismissLayer({
    open,
    surfaceRef: popoverRef,
    anchorRefs: virtualAnchor ? [] : [anchorRef],
    onDismiss: () => hide(false),
    onEscape: () => hide(true),
  })

  useEffect(() => {
    if (!open) return
    const resolve = resolvePortalTargetRef.current
    const anchor = anchorRef.current
    const next = resolve
      ? resolve(anchor)
      : (anchor?.closest<HTMLElement>('dialog[open]') ?? document.body)
    if (next) setPortalTarget(next)
  }, [open])

  const anchorTop = virtualAnchor?.top
  const anchorLeft = virtualAnchor?.left
  const anchorWidth = virtualAnchor?.width
  const anchorBottom = virtualAnchor?.bottom

  useLayoutEffect(() => {
    if (!open) return
    const controller = { anchorRef, popoverRef }
    const layout = { gap, margin, maxHeight, matchAnchorWidth, align }
    const measuredVirtualAnchor =
      anchorTop === undefined || anchorLeft === undefined || anchorWidth === undefined || anchorBottom === undefined
        ? null
        : { top: anchorTop, left: anchorLeft, width: anchorWidth, bottom: anchorBottom }
    const update = () => {
      const next = measure(controller, layout, measuredVirtualAnchor)
      if (!next) return
      setPlacement((current) => (samePlacement(current, next.placement) ? current : next.placement))
      setTransformOrigin((current) => (current === next.transformOrigin ? current : next.transformOrigin))
    }
    update()
    window.addEventListener('resize', update)
    window.addEventListener('scroll', update, true)
    return () => {
      window.removeEventListener('resize', update)
      window.removeEventListener('scroll', update, true)
    }
  }, [open, gap, margin, maxHeight, matchAnchorWidth, align, anchorTop, anchorLeft, anchorWidth, anchorBottom])

  useEffect(() => {
    if (!open || initialFocus !== 'first-menuitem') return
    const frame = requestAnimationFrame(() => {
      popoverRef.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    })
    return () => cancelAnimationFrame(frame)
  }, [open, initialFocus])

  return { open, anchorRef, popoverRef, placement, transformOrigin, portalTarget, show, hide, toggle }
}
