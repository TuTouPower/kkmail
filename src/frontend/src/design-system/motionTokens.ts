export const IS_TEST_ENV = import.meta.env.MODE === 'test'

export const EASE_OUT_QUINT = [0.23, 1, 0.32, 1] as const
export const EASE_OUT_EXPO = [0.16, 1, 0.3, 1] as const

export const SPRING_SNAPPY = { type: 'spring', duration: 0.34, bounce: 0.14 } as const
export const SPRING_HEIGHT = { type: 'spring', duration: 0.32, bounce: 0.06 } as const
export const SPRING_CRISP = { type: 'spring', duration: 0.26, bounce: 0 } as const

export const POPOVER_ENTER_TRANSITION = { duration: 0.16, ease: EASE_OUT_QUINT } as const
export const POPOVER_EXIT_TRANSITION = { duration: 0.12, ease: EASE_OUT_QUINT } as const
