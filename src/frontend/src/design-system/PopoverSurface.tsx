import { AnimatePresence, motion } from 'motion/react'
import { createPortal } from 'react-dom'
import { useEffect, useState, type CSSProperties, type HTMLAttributes, type ReactNode } from 'react'
import { IS_TEST_ENV, POPOVER_ENTER_TRANSITION, POPOVER_EXIT_TRANSITION } from './motionTokens'
import type { PopoverController, PopoverPlacement } from './usePopover'

type PopoverSurfaceController = Pick<PopoverController, 'open' | 'popoverRef' | 'placement' | 'portalTarget'> & {
  transformOrigin?: string
}

export type PopoverSurfaceProps = HTMLAttributes<HTMLDivElement> & {
  controller: PopoverSurfaceController
  children: ReactNode
  [dataAttribute: `data-${string}`]: string | undefined
}

export function PopoverSurface({ controller, children, style, ...rest }: PopoverSurfaceProps) {
  const { open, popoverRef, placement, transformOrigin, portalTarget } = controller
  const [lastPlacement, setLastPlacement] = useState<PopoverPlacement | null>(placement)
  const [lastOrigin, setLastOrigin] = useState<string>(transformOrigin ?? '50% 0px')

  useEffect(() => {
    if (placement) {
      // oxlint-disable-next-line react/set-state-in-effect -- retain last measured coordinates across asymmetric exit animation.
      setLastPlacement(placement)
    }
  }, [placement])

  useEffect(() => {
    if (transformOrigin) {
      // oxlint-disable-next-line react/set-state-in-effect -- retain last transformOrigin across asymmetric exit animation.
      setLastOrigin(transformOrigin)
    }
  }, [transformOrigin])

  if (IS_TEST_ENV) {
    if (!open) return null
    const surfaceStyle: CSSProperties = {
      position: 'fixed',
      top: placement?.top ?? 0,
      left: placement?.left ?? 0,
      maxHeight: placement?.maxHeight,
      visibility: placement ? 'visible' : 'hidden',
      transformOrigin: transformOrigin ?? '50% 0px',
      ...(placement?.width !== undefined ? { width: placement.width } : {}),
      ...style,
    }
    return createPortal(
      <div ref={popoverRef} style={surfaceStyle} {...rest}>
        {children}
      </div>,
      portalTarget ?? document.body,
    )
  }

  if (typeof document === 'undefined') return null
  const activePlacement = placement ?? lastPlacement
  const activeOrigin = transformOrigin ?? lastOrigin
  const surfaceStyle: CSSProperties = {
    position: 'fixed',
    top: activePlacement?.top ?? 0,
    left: activePlacement?.left ?? 0,
    maxHeight: activePlacement?.maxHeight,
    visibility: activePlacement ? 'visible' : 'hidden',
    transformOrigin: activeOrigin,
    pointerEvents: open ? 'auto' : 'none',
    ...(activePlacement?.width !== undefined ? { width: activePlacement.width } : {}),
    ...style,
  }

  const forwardedProps = { ...rest }
  if (!open && 'data-select-open' in forwardedProps) {
    delete forwardedProps['data-select-open']
  }

  const {
    onDrag: _onDrag,
    onDragStart: _onDragStart,
    onDragEnd: _onDragEnd,
    onAnimationStart: _onAnimationStart,
    ...motionSafeProps
  } = forwardedProps

  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div
          key="popover-surface"
          ref={popoverRef}
          initial={{ opacity: 0, scale: 0.96, filter: 'blur(4px)' }}
          animate={{ opacity: 1, scale: 1, filter: 'blur(0px)', transition: POPOVER_ENTER_TRANSITION }}
          exit={{ opacity: 0, scale: 0.97, filter: 'blur(3px)', transition: POPOVER_EXIT_TRANSITION }}
          style={surfaceStyle}
          {...motionSafeProps}
        >
          {children}
        </motion.div>
      )}
    </AnimatePresence>,
    portalTarget ?? document.body,
  )
}
