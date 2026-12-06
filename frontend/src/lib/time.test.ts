import { describe, expect, it } from 'vitest'
import { departureForOffset, formatDuration, formatMiles, formatSliderLabel, hourFromStart, localInputToUtcIso, nextWholeHour, shiftIso, toLocalInputValue } from './time'

describe('time helpers', () => {
  it('formats durations', () => {
    expect(formatDuration(2400)).toBe('40 min')
    expect(formatDuration(56693)).toBe('15 h 45 min')
    expect(formatDuration(3600)).toBe('1 h 00 min')
  })
  it('formats miles', () => {
    expect(formatMiles(8.44)).toBe('8.4 mi')
    expect(formatMiles(1018.5)).toBe('1,019 mi')
  })
  it('next whole hour is strictly later', () => {
    const d = nextWholeHour(new Date(2026, 11, 6, 13, 0, 0))
    expect(d.getHours()).toBe(14)
    expect(d.getMinutes()).toBe(0)
    expect(nextWholeHour(new Date(2026, 11, 6, 13, 41)).getHours()).toBe(14)
    expect(nextWholeHour(new Date(2026, 11, 6, 23, 30)).getDate()).toBe(7)
  })
  it('round-trips local input to UTC ISO', () => {
    const local = toLocalInputValue(new Date(2026, 11, 6, 9, 5))
    expect(local).toBe('2026-12-06T09:05')
    const iso = localInputToUtcIso(local)
    expect(iso).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:05:00Z$/)
    expect(new Date(iso).getTime()).toBe(new Date(2026, 11, 6, 9, 5).getTime())
    expect(() => localInputToUtcIso('nope')).toThrow()
  })
  it('shifts departures by an offset (departure-offset helper)', () => {
    expect(shiftIso('2026-12-06T14:00:00Z', 6)).toBe('2026-12-06T20:00:00Z')
    expect(shiftIso('2026-12-06T22:00:00Z', 4)).toBe('2026-12-07T02:00:00Z')
    expect(departureForOffset('2026-12-06T14:00:00Z', 2)).toBe('2026-12-06T16:00:00Z')
    expect(departureForOffset('2026-12-06T14:00:00Z', 2, '2026-12-06T16:00:00Z')).toBe('2026-12-06T16:00:00Z')
  })
  it('labels the slider with day, local time and offset', () => {
    const start = new Date(2026, 11, 5, 8, 0).toISOString() // Sat local
    expect(formatSliderLabel(start, 6)).toBe('Sat 14:00 · +6 h')
    expect(formatSliderLabel(start, 5.6)).toBe('Sat 14:00 · +6 h')
  })
  it('maps an instant to a heatmap hour, clamped', () => {
    const s = '2026-12-06T10:00:00Z'
    expect(hourFromStart(s, '2026-12-06T14:30:00Z')).toBe(4.5)
    expect(hourFromStart(s, '2026-12-05T10:00:00Z')).toBe(0)
    expect(hourFromStart(s, '2026-12-20T10:00:00Z')).toBe(48)
  })
})

import { formatDayTimeTz, formatRestLength } from './time'
describe('tz helpers', () => {
  it('adds a timezone abbreviation', () => {
    expect(formatDayTimeTz(new Date(Date.UTC(2026, 11, 6, 14, 30)))).toMatch(/^[A-Z][a-z]{2} \d{2}:\d{2} \S+$/)
  })
  it('formats rest lengths', () => {
    expect(formatRestLength(1800)).toBe('30 min')
    expect(formatRestLength(36000)).toBe('10 h')
  })
})
