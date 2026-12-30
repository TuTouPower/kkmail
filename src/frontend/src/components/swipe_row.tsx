import { useRef, type ReactNode } from 'react'

type Props = {
  id: string
  active: string
  setActive: (id: string) => void
  disabled?: boolean
  height: number
  read: boolean | null
  toggle: () => void
  remove: () => void
  children: ReactNode
}

export function SwipeRow({ id, active, setActive, disabled, height, read, toggle, remove, children }: Props) {
  const start = useRef<{clientX:number; clientY:number} | null>(null)
  const side = disabled ? '' : active === '+' + id ? '+' : active === '-' + id ? '-' : ''
  const action = side && <button type="button" className="sort-btn"
    style={{ flex: '0 0 78px', color: side === '-' ? 'var(--red)' : undefined, height: '100%' }}
    onClick={() => { setActive(''); if (side === '-') remove(); else toggle() }}>
    {side === '-' ? '删除' : read ? '标为未读' : '标为已读'}
  </button>
  return <div className="message-row-slot" style={{ height, touchAction: disabled ? undefined : 'pan-y pinch-zoom' }}
    onTouchStart={e => {
      start.current = !disabled && e.touches.length === 1 ? e.touches[0] : null
      if (active && !side) setActive('')
    }}
    onTouchCancel={() => { start.current = null }}
    onTouchEnd={e => {
      const origin = start.current
      start.current = null
      if (disabled || !origin || !e.changedTouches.length) return
      const dx = e.changedTouches[0].clientX - origin.clientX
      const dy = e.changedTouches[0].clientY - origin.clientY
      if (Math.abs(dx) < 48 || Math.abs(dx) < Math.abs(dy) * 2) return
      const next = dx > 0 ? '+' : '-'
      setActive(side && side !== next ? '' : next + id)
    }}>
    {side === '+' && action}
    <div style={{ flex: side ? '0 0 auto' : '1 1 auto', minWidth: 0, width: side ? 'calc(100% - 78px)' : '100%' }}>
      {children}
    </div>
    {side === '-' && action}
  </div>
}
