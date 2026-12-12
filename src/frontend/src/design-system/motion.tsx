import NumberFlow from '@number-flow/react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { EASE_OUT_QUINT, IS_TEST_ENV, SPRING_CRISP, SPRING_HEIGHT, SPRING_SNAPPY } from './motionTokens'

/**
 * Shared `layoutId` gliding background pill for segmented controls, nav items, and active cards.
 */
export function GlidingPill({
  layoutId,
  className = 'ds-gliding-pill',
  style,
}: {
  layoutId: string
  className?: string
  style?: CSSProperties
}) {
  if (IS_TEST_ENV) {
    return <span className={className} style={style} aria-hidden="true" />
  }
  return (
    <motion.span
      layoutId={layoutId}
      transition={SPRING_SNAPPY}
      className={className}
      style={style}
      aria-hidden="true"
    />
  )
}

/**
 * Tabular rolling number powered by `@number-flow/react` in browser runtime,
 * with clean synchronous fallback in JSDOM and for unknown (`null`) values.
 */
export function RollingNumber({
  value,
  unknownFallback = '—',
  className = '',
}: {
  value: number | null | undefined
  unknownFallback?: string
  className?: string
}) {
  const cls = className ? `ds-tabular-num ${className}` : 'ds-tabular-num'
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return IS_TEST_ENV && !className ? <>{unknownFallback}</> : <span className={cls}>{unknownFallback}</span>
  }
  if (IS_TEST_ENV) {
    return className ? <span className={cls}>{value}</span> : <>{value}</>
  }
  return (
    <span className={cls} aria-label={String(value)}>
      <NumberFlow value={value} trend={0} respectMotionPreference aria-hidden="true" />
    </span>
  )
}

/**
 * Zero-snap auto-height wrapper that observes inner content bounds via `ResizeObserver`
 * and smoothly spring-animates vertical resizing without clipping when unmeasured.
 */
export function SmoothHeight({
  children,
  className = '',
  innerClassName = '',
  style,
}: {
  children: ReactNode
  className?: string
  innerClassName?: string
  style?: CSSProperties
}) {
  const innerRef = useRef<HTMLDivElement | null>(null)
  const [height, setHeight] = useState<number | 'auto'>('auto')

  useEffect(() => {
    if (IS_TEST_ENV || typeof ResizeObserver === 'undefined') return
    const element = innerRef.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      if (!entry) return
      const measured = entry.borderBoxSize?.[0]?.blockSize ?? entry.contentRect.height
      if (measured > 0) setHeight(measured)
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  if (IS_TEST_ENV || height === 'auto') {
    return (
      <div className={className} style={style}>
        <div ref={innerRef} className={innerClassName}>
          {children}
        </div>
      </div>
    )
  }

  return (
    <motion.div
      animate={{ height }}
      initial={false}
      transition={SPRING_HEIGHT}
      className={className}
      style={{ overflow: 'hidden', flexShrink: 0, ...style }}
    >
      <div ref={innerRef} className={innerClassName}>
        {children}
      </div>
    </motion.div>
  )
}

/**
 * Interruptible vertical height + opacity disclosure for tree subtrees, inline forms,
 * contextual toolbars, and inline feedback banners.
 */
export function CollapseDisclosure({
  open,
  children,
  className = '',
}: {
  open: boolean
  children: ReactNode
  className?: string
}) {
  const innerRef = useRef<HTMLDivElement | null>(null)
  const [contentHeight, setContentHeight] = useState<number | null>(null)

  useEffect(() => {
    if (IS_TEST_ENV || !open || typeof ResizeObserver === 'undefined') return
    const element = innerRef.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      if (!entry) return
      const measured = entry.borderBoxSize?.[0]?.blockSize ?? entry.contentRect.height
      if (measured > 0) setContentHeight(measured)
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [open])

  if (IS_TEST_ENV) {
    return open ? <>{children}</> : null
  }
  return (
    <AnimatePresence initial={false}>
      {open && (
        <motion.div
          key="disclosure"
          initial={{ height: 0, opacity: 0 }}
          animate={{ height: contentHeight ?? 'auto', opacity: 1 }}
          exit={{ height: 0, opacity: 0 }}
          transition={SPRING_HEIGHT}
          className={className}
          style={{ overflow: 'hidden', flexShrink: 0 }}
        >
          <div ref={innerRef}>{children}</div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

/**
 * Tactile blur-scale swap for stateful icons (`Copy -> Check`, `Sun -> Moon`, `Mail -> MailOpen`).
 */
export function IconSwap({
  stateKey,
  children,
  className = 'ds-icon-swap',
}: {
  stateKey: string
  children: ReactNode
  className?: string
}) {
  if (IS_TEST_ENV) {
    return <span className={className}>{children}</span>
  }
  return (
    <AnimatePresence mode="popLayout" initial={false}>
      <motion.span
        key={stateKey}
        initial={{ opacity: 0, scale: 0.85, filter: 'blur(2.5px)' }}
        animate={{ opacity: 1, scale: 1, filter: 'blur(0px)' }}
        exit={{ opacity: 0, scale: 0.85, filter: 'blur(2px)' }}
        transition={{ duration: 0.15, ease: EASE_OUT_QUINT }}
        className={className}
      >
        {children}
      </motion.span>
    </AnimatePresence>
  )
}

/**
 * Spring-animated chevron wrapper that preserves 0px layout footprint (`18x26` slot untouched).
 */
export function AnimatedChevron({
  expanded,
  children,
}: {
  expanded: boolean
  children: ReactNode
}) {
  if (IS_TEST_ENV) {
    return <>{children}</>
  }
  return (
    <motion.span
      animate={{ rotate: expanded ? 90 : 0 }}
      initial={false}
      transition={SPRING_CRISP}
      style={{ display: 'inline-grid', placeItems: 'center' }}
    >
      {children}
    </motion.span>
  )
}
