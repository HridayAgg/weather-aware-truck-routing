export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' && !!window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches

export const isMobileLayout = (): boolean => typeof window !== 'undefined' && window.matchMedia('(max-width: 767px)').matches
