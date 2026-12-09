import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Check, Copy } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { IconSwap } from '../design-system/motion'
import { IS_TEST_ENV, POPOVER_ENTER_TRANSITION, POPOVER_EXIT_TRANSITION } from '../design-system/motionTokens'
import { copyTextToClipboard } from '../lib/clipboard'

interface CopyAddressProps {
  address: string
  children?: ReactNode
  className?: string
  variant?: 'text' | 'icon'
}

export const COPY_FEEDBACK_MAX_WIDTH_PX = 288

interface CopyFeedback {
  message: string
  failed: boolean
  left: number
  top: number
  placedAbove: boolean
}

function isCopyableEmail(address: string): boolean {
  const value = address.trim()
  const at = value.indexOf('@')
  return at > 0 && at === value.lastIndexOf('@') && at < value.length - 1 && !/[\s<>;,]/.test(value)
}

export default function CopyAddress({ address, children, className = '', variant = 'text' }: CopyAddressProps) {
  const [feedback, setFeedback] = useState<CopyFeedback | null>(null)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const mountedRef = useRef(true)
  const normalizedAddress = address.trim()

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (timerRef.current !== null) clearTimeout(timerRef.current)
    }
  }, [])

  async function copyAddress(event: MouseEvent<HTMLButtonElement>) {
    event.preventDefault()
    event.stopPropagation()
    const bounds = event.currentTarget.getBoundingClientRect()
    try {
      await copyTextToClipboard(normalizedAddress)
      if (!mountedRef.current) return
      showFeedback('已复制地址', 2000, false, bounds)
    } catch (error) {
      if (!mountedRef.current) return
      const reason = error instanceof Error ? error.message.trim() : String(error).trim()
      showFeedback(`复制失败：${reason || '剪贴板写入失败'}。请手动选择并复制地址`, 5000, true, bounds)
    }
  }

  function showFeedback(message: string, delayMs: number, failed: boolean, bounds: DOMRect) {
    if (timerRef.current !== null) clearTimeout(timerRef.current)
    const tooltipHeight = 48
    const fitsBelow = bounds.bottom + tooltipHeight + 8 <= window.innerHeight
    const top = fitsBelow ? bounds.bottom + 4 : Math.max(8, bounds.top - tooltipHeight - 4)
    const effectiveWidth = Math.min(COPY_FEEDBACK_MAX_WIDTH_PX, Math.max(0, window.innerWidth - 16))
    const left = Math.max(8, Math.min(bounds.left, window.innerWidth - effectiveWidth - 8))
    setFeedback({ message, failed, left, top, placedAbove: !fitsBelow })
    timerRef.current = setTimeout(() => {
      timerRef.current = null
      setFeedback(null)
    }, delayMs)
  }

  if (!isCopyableEmail(normalizedAddress)) return <>{children ?? address}</>

  const copied = Boolean(feedback && !feedback.failed)

  return (
    <span className={`copy-address-control${variant === 'icon' ? ' is-icon' : ''}`} data-no-drag="true">
      <button
        type="button"
        className={`${variant === 'icon' ? 'copy-address-button' : 'copy-address-text'}${className ? ` ${className}` : ''}`}
        data-copied={copied ? 'true' : undefined}
        aria-label={`复制邮箱地址 ${normalizedAddress}`}
        title={feedback?.message || '复制邮箱地址'}
        onClick={(event) => void copyAddress(event)}
      >
        {variant === 'icon' ? (
          <IconSwap stateKey={copied ? 'copied' : 'copy'}>
            {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
          </IconSwap>
        ) : (
          children ?? normalizedAddress
        )}
      </button>
      {typeof document !== 'undefined' &&
        (IS_TEST_ENV
          ? feedback &&
            createPortal(
              <span
                className="copy-address-feedback"
                data-failed={feedback.failed}
                style={{
                  left: feedback.left,
                  top: feedback.top,
                  maxWidth: `min(${COPY_FEEDBACK_MAX_WIDTH_PX}px, calc(100vw - 16px))`,
                }}
                role="status"
                aria-live="polite"
              >
                {feedback.message}
              </span>,
              document.body,
            )
          : createPortal(
              <AnimatePresence>
                {feedback && (
                  <motion.span
                    key="copy-feedback"
                    className="copy-address-feedback"
                    data-failed={feedback.failed}
                    initial={{ opacity: 0, scale: 0.95, y: feedback.placedAbove ? 3 : -3, filter: 'blur(3px)' }}
                    animate={{
                      opacity: 1,
                      scale: 1,
                      y: 0,
                      filter: 'blur(0px)',
                      transition: POPOVER_ENTER_TRANSITION,
                    }}
                    exit={{ opacity: 0, scale: 0.96, filter: 'blur(2px)', transition: POPOVER_EXIT_TRANSITION }}
                    style={{
                      left: feedback.left,
                      top: feedback.top,
                      transformOrigin: `16px ${feedback.placedAbove ? '100%' : '0px'}`,
                      maxWidth: `min(${COPY_FEEDBACK_MAX_WIDTH_PX}px, calc(100vw - 16px))`,
                    }}
                    role="status"
                    aria-live="polite"
                  >
                    {feedback.message}
                  </motion.span>
                )}
              </AnimatePresence>,
              document.body,
            ))}
    </span>
  )
}
