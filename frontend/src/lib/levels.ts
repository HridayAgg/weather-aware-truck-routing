import type { Level } from '../types'

export const LEVELS: Level[] = ['LOW', 'MODERATE', 'HIGH', 'SEVERE', 'NO_TRAVEL']

export const LEVEL_COLOR: Record<Level, string> = {
  LOW: '#2E9E5B',
  MODERATE: '#E3B505',
  HIGH: '#F08A24',
  SEVERE: '#D7263D',
  NO_TRAVEL: '#6B1E9E',
}

export const LEVEL_LABEL: Record<Level, string> = {
  LOW: 'Low',
  MODERATE: 'Moderate',
  HIGH: 'High',
  SEVERE: 'Severe',
  NO_TRAVEL: 'No Travel',
}

export const levelIndex = (l: Level): number => LEVELS.indexOf(l)

/** Text colour that stays readable on top of a level colour fill. */
export const LEVEL_INK: Record<Level, string> = {
  LOW: '#ffffff',
  MODERATE: '#1f1a00',
  HIGH: '#241100',
  SEVERE: '#ffffff',
  NO_TRAVEL: '#ffffff',
}

/** Darker text-safe variants for coloured text on white. */
export const LEVEL_TEXT: Record<Level, string> = {
  LOW: '#1d7a43',
  MODERATE: '#8a6d00',
  HIGH: '#b45d0c',
  SEVERE: '#b01a2f',
  NO_TRAVEL: '#6B1E9E',
}

export const ROUTE_COLORS: Record<string, string> = { A: '#2563EB', B: '#0F766E', C: '#9A3412' }
