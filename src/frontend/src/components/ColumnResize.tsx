import { useCallback, useEffect, useRef, useState } from 'react'

export default function ColumnResize({
  ariaLabel,
  value,
  min,
  max,
  onDrag,
  onDragEnd,
}: {
  ariaLabel: string
  value: number
  min: number
  max: number
  onDrag: (deltaX: number) => void
  onDragEnd?: () => void
}) {
  const [dragging, setDragging] = useState(false)
  const lastX = useRef(0)
  const onDragRef = useRef(onDrag)
  const onDragEndRef = useRef(onDragEnd)
  const activeDragEndRef = useRef<(() => void) | null>(null)
  const keyboardActiveRef = useRef(false)

  const endKeyboardResize = useCallback(() => {
    if (!keyboardActiveRef.current) return
    keyboardActiveRef.current = false
    setDragging(false)
    onDragEndRef.current?.()
  }, [])

  useEffect(() => {
    onDragRef.current = onDrag
    onDragEndRef.current = onDragEnd
  }, [onDrag, onDragEnd])

  useEffect(
    () => () => {
      activeDragEndRef.current?.()
      activeDragEndRef.current = null
    },
    [],
  )

  const onPointerDown = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    activeDragEndRef.current?.()
    lastX.current = e.clientX
    const target = e.currentTarget
    const pointerId = e.pointerId
    target.setPointerCapture(pointerId)
    setDragging(true)

    const prevCursor = document.body.style.cursor
    const prevUserSelect = document.body.style.userSelect
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'

    const move = (ev: PointerEvent) => {
      const dx = ev.clientX - lastX.current
      lastX.current = ev.clientX
      if (dx) onDragRef.current(dx)
    }

    const end = () => {
      if (activeDragEndRef.current === end) activeDragEndRef.current = null
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', end)
      window.removeEventListener('pointercancel', end)
      document.body.style.cursor = prevCursor
      document.body.style.userSelect = prevUserSelect
      try {
        if (target.hasPointerCapture(pointerId)) target.releasePointerCapture(pointerId)
      } catch {
        /* capture already lost */
      }
      setDragging(false)
      onDragEndRef.current?.()
    }

    activeDragEndRef.current = end
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', end)
    window.addEventListener('pointercancel', end)
  }, [])

  return (
    <div
      className="column-resize"
      data-dragging={dragging ? 'true' : undefined}
      role="separator"
      aria-orientation="vertical"
      aria-label={ariaLabel}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      tabIndex={0}
      onPointerDown={onPointerDown}
      onKeyDown={(e) => {
        if (e.key === 'ArrowLeft') {
          keyboardActiveRef.current = true
          setDragging(true)
          onDragRef.current(-8)
        }
        if (e.key === 'ArrowRight') {
          keyboardActiveRef.current = true
          setDragging(true)
          onDragRef.current(8)
        }
      }}
      onKeyUp={(e) => {
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') endKeyboardResize()
      }}
      onBlur={endKeyboardResize}
    >
      <span className="column-resize-pill" aria-hidden="true" />
    </div>
  )
}
