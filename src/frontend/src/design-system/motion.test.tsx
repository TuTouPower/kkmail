import { describe, expect, it } from 'vitest'
import { render } from '../test/render'
import {
  AnimatedChevron,
  CollapseDisclosure,
  GlidingPill,
  IconSwap,
  RollingNumber,
  SmoothHeight,
} from './motion'
import {
  EASE_OUT_QUINT,
  POPOVER_ENTER_TRANSITION,
  POPOVER_EXIT_TRANSITION,
  SPRING_HEIGHT,
  SPRING_SNAPPY,
} from './motionTokens'
import { computePopoverPlacement, computePopoverTransformOrigin } from './usePopover'

describe('design-system motion primitives and popover origin', () => {
  it('exposes physical spring and asymmetric popover timing tokens', () => {
    expect(EASE_OUT_QUINT).toEqual([0.23, 1, 0.32, 1])
    expect(SPRING_SNAPPY).toEqual({ type: 'spring', duration: 0.34, bounce: 0.14 })
    expect(SPRING_HEIGHT).toEqual({ type: 'spring', duration: 0.32, bounce: 0.06 })
    expect(POPOVER_EXIT_TRANSITION.duration).toBeLessThan(POPOVER_ENTER_TRANSITION.duration)
  })

  it('computes trigger-anchored transformOrigin for menus and width-matched selects', () => {
    const anchor = { top: 40, left: 200, width: 32, bottom: 72 }
    const viewport = { width: 1024, height: 768 }
    const menuPlacement = computePopoverPlacement(anchor, { width: 180, height: 120 }, viewport)
    expect(menuPlacement.placement).toBe('bottom')
    expect(computePopoverTransformOrigin(anchor, menuPlacement, 180, false)).toBe('16px 0px')

    const lowAnchor = { top: 700, left: 960, width: 36, bottom: 732 }
    const flippedPlacement = computePopoverPlacement(lowAnchor, { width: 180, height: 140 }, viewport)
    expect(flippedPlacement.placement).toBe('top')
    expect(computePopoverTransformOrigin(lowAnchor, flippedPlacement, 180, false)).toBe('142px 100%')
    expect(computePopoverTransformOrigin(lowAnchor, flippedPlacement, 180, true)).toBe('50% 100%')
  })

  it('renders RollingNumber with finite counts and unknown fallback', async () => {
    const known = await render(
      <div data-testid="known">
        <RollingNumber value={42} /> 封未读
      </div>,
    )
    expect(known.container.querySelector('[data-testid="known"]')?.textContent).toBe('42 封未读')
    known.unmount()

    const unknown = await render(
      <div data-testid="unknown">
        <RollingNumber value={null} unknownFallback="-" />
      </div>,
    )
    expect(unknown.container.querySelector('[data-testid="unknown"]')?.textContent).toBe('-')
    unknown.unmount()
  })

  it('renders GlidingPill, SmoothHeight, CollapseDisclosure, IconSwap, and AnimatedChevron cleanly', async () => {
    const view = await render(
      <div>
        <GlidingPill layoutId="test-pill" />
        <SmoothHeight className="outer-box">
          <span>自适应内容</span>
        </SmoothHeight>
        <CollapseDisclosure open={true}>
          <span data-testid="open-disclosure">展开项</span>
        </CollapseDisclosure>
        <CollapseDisclosure open={false}>
          <span data-testid="closed-disclosure">折叠项</span>
        </CollapseDisclosure>
        <IconSwap stateKey="copied">
          <span data-testid="swapped-icon">已复制</span>
        </IconSwap>
        <AnimatedChevron expanded={true}>
          <span data-testid="chevron">▸</span>
        </AnimatedChevron>
      </div>,
    )

    expect(view.container.querySelector('.ds-gliding-pill')).not.toBeNull()
    expect(view.container.textContent).toContain('自适应内容')
    expect(view.container.querySelector('[data-testid="open-disclosure"]')).not.toBeNull()
    expect(view.container.querySelector('[data-testid="closed-disclosure"]')).toBeNull()
    expect(view.container.querySelector('[data-testid="swapped-icon"]')).not.toBeNull()
    expect(view.container.querySelector('[data-testid="chevron"]')).not.toBeNull()
    view.unmount()
  })
})
