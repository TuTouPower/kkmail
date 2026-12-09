import { memo, useCallback, useEffect, useRef, useState } from 'react'
import { copyTextToClipboard } from '../lib/clipboard'
import { formatUiReferenceText } from '../lib/uiReference'
import { matchesShortcut, getDefaultShortcut } from '../lib/ui_shortcut'
import { resolveBadgePositions, type ElementBadge } from '../lib/ui_reference_overlay'
import { useMailStore } from '../store/mailStore'

function sameBadgePositions(current: ElementBadge[], next: ElementBadge[]): boolean {
  return (
    current.length === next.length &&
    current.every((badge, index) => {
      const candidate = next[index]
      return (
        badge.id === candidate.id &&
        badge.key === candidate.key &&
        badge.top === candidate.top &&
        badge.left === candidate.left
      )
    })
  )
}

export const UiReferenceOverlay = memo(function UiReferenceOverlay() {
  const [active, setActive] = useState(false)
  const [badges, setBadges] = useState<ElementBadge[]>([])
  const [toast, setToast] = useState<{ text: string; error?: boolean } | null>(null)
  const overlayRef = useRef<HTMLDivElement>(null)
  const badgesRef = useRef<ElementBadge[]>([])

  const scanElements = useCallback(() => {
    if (!active) return
    const elements = document.querySelectorAll<HTMLElement>('[data-ui]')
    const rawList: Array<{ id: string; top: number; left: number }> = []
    elements.forEach((el) => {
      const id = el.getAttribute('data-ui')
      if (!id) return
      const rect = el.getBoundingClientRect()
      if (rect.width <= 0 || rect.height <= 0) return
      const style = window.getComputedStyle(el)
      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return
      if (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth) {
        return
      }
      rawList.push({ id, top: Math.max(0, rect.top + 2), left: Math.max(0, rect.left + 2) })
    })
    const nextBadges = resolveBadgePositions(rawList, window.innerWidth)
    if (!sameBadgePositions(badgesRef.current, nextBadges)) {
      badgesRef.current = nextBadges
      setBadges(nextBadges)
    }
  }, [active])

  const configuredShortcut = useMailStore((s) => s.uiReferenceShortcut)
  const activeShortcut = configuredShortcut || getDefaultShortcut()

  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (matchesShortcut(e, activeShortcut)) {
        e.preventDefault()
        e.stopPropagation()
        setActive((prev) => !prev)
        return
      }
      if (active && e.key === 'Escape') {
        e.preventDefault()
        e.stopPropagation()
        setActive(false)
      }
    }
    window.addEventListener('keydown', handleKeyDown, true)
    return () => window.removeEventListener('keydown', handleKeyDown, true)
  }, [active, activeShortcut])

  useEffect(() => {
    if (!active) {
      // oxlint-disable react/set-state-in-effect -- clear transient overlay state when the shortcut closes the overlay.
      badgesRef.current = []
      setBadges([])
      setToast(null)
      // oxlint-enable react/set-state-in-effect
      return
    }
    scanElements()
    let scheduledFrame: number | null = null
    const scheduleScan = () => {
      if (scheduledFrame !== null) return
      scheduledFrame = window.requestAnimationFrame(() => {
        scheduledFrame = null
        scanElements()
      })
    }
    const onScrollOrResize = () => {
      scheduleScan()
    }
    window.addEventListener('scroll', onScrollOrResize, true)
    window.addEventListener('resize', onScrollOrResize)
    const observer = new MutationObserver((mutations) => {
      const overlay = overlayRef.current
      if (overlay && mutations.every((mutation) => overlay.contains(mutation.target))) return
      scheduleScan()
    })
    observer.observe(document.body, { childList: true, subtree: true, attributes: true })
    return () => {
      window.removeEventListener('scroll', onScrollOrResize, true)
      window.removeEventListener('resize', onScrollOrResize)
      observer.disconnect()
      if (scheduledFrame !== null) window.cancelAnimationFrame(scheduledFrame)
    }
  }, [active, scanElements])

  useEffect(() => {
    if (!toast) return
    const timer = setTimeout(() => {
      setToast(null)
    }, 2500)
    return () => clearTimeout(timer)
  }, [toast])

  const handleCopy = async (id: string, e: React.MouseEvent) => {
    e.preventDefault()
    e.stopPropagation()
    const text = formatUiReferenceText(id)
    try {
      await copyTextToClipboard(text)
      setToast({ text: `已复制引用：${text}` })
    } catch {
      setToast({ text: `复制失败：剪贴板不可用或未获授权`, error: true })
    }
  }

  if (!active) return null

  return (
    <div ref={overlayRef} className="ui-reference-overlay" aria-live="polite">
      {badges.map((b) => (
        <button
          key={b.key}
          type="button"
          className="ui-ref-badge"
          style={{ top: `${b.top}px`, left: `${b.left}px` }}
          title={`点击复制引用：${formatUiReferenceText(b.id)}`}
          aria-label={`UI 编号 ${b.id}`}
          onClick={(e) => void handleCopy(b.id, e)}
        >
          {b.id}
        </button>
      ))}
      {toast && (
        <div role={toast.error ? 'alert' : 'status'} className={`ui-ref-toast${toast.error ? ' is-error' : ''}`}>
          {toast.text}
        </div>
      )}
    </div>
  )
})

export default UiReferenceOverlay
