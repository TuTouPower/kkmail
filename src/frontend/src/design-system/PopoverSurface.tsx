import { createPortal } from 'react-dom'
import type { CSSProperties, HTMLAttributes, ReactNode } from 'react'
import type { PopoverController } from './usePopover'

type PopoverSurfaceController = Pick<PopoverController, 'open' | 'popoverRef' | 'placement' | 'portalTarget'>

export type PopoverSurfaceProps = HTMLAttributes<HTMLDivElement> & {
  controller: PopoverSurfaceController
  children: ReactNode
  [dataAttribute: `data-${string}`]: string | undefined
}

/** Portal the popover into the nearest open dialog (top layer) or document body. */
export function PopoverSurface({ controller, children, style, ...rest }: PopoverSurfaceProps) {
  const { open, popoverRef, placement, portalTarget } = controller
  if (!open) return null
  const surfaceStyle: CSSProperties = {
    position: 'fixed',
    top: placement?.top ?? 0,
    left: placement?.left ?? 0,
    maxHeight: placement?.maxHeight,
    visibility: placement ? 'visible' : 'hidden',
    ...(placement?.width !== undefined ? { width: placement.width } : {}),
    ...style,
  }
  return createPortal(
    <div ref={popoverRef} style={surfaceStyle} {...rest}>{children}</div>,
    portalTarget ?? document.body,
  )
}
