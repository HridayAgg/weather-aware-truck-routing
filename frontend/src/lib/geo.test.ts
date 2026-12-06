import { describe, expect, it } from 'vitest'
import { cumulativeMiles, haversineMi, ownedRanges, pointAtMile, sliceByMile } from './geo'
import type { LonLat } from '../types'
import { niceStep } from '../components/RiskChart'
import { optionLevel } from '../components/DepartureAdvisor'
import { LEVEL_COLOR } from './levels'

const line: LonLat[] = [[0, 0], [1, 0], [2, 0]]

describe('geo', () => {
  it('haversine ~69 miles per degree at the equator', () => {
    expect(haversineMi([0, 0], [1, 0])).toBeCloseTo(69.09, 1)
  })
  it('rescales the cumulative profile to the routed distance', () => {
    const c = cumulativeMiles(line, 200)
    expect(c[0]).toBe(0)
    expect(c[2]).toBeCloseTo(200, 6)
    expect(c[1]).toBeCloseTo(100, 4)
  })
  it('interpolates points and clamps', () => {
    const c = cumulativeMiles(line, 200)
    expect(pointAtMile(line, c, 50)[0]).toBeCloseTo(0.5, 6)
    expect(pointAtMile(line, c, -5)).toEqual([0, 0])
    expect(pointAtMile(line, c, 999)).toEqual([2, 0])
  })
  it('slices between miles', () => {
    const c = cumulativeMiles(line, 200)
    const s = sliceByMile(line, c, 50, 150)
    expect(s.map((p) => p[0])).toEqual([0.5, 1, 1.5])
  })
  it('owned ranges split at midpoints', () => {
    expect(ownedRanges([{ mile: 0 }, { mile: 25 }, { mile: 50 }, { mile: 60 }], 60)).toEqual([[0, 12.5], [12.5, 37.5], [37.5, 55], [55, 60]])
  })
})

describe('chart helpers', () => {
  it('chooses nice axis steps', () => {
    expect(niceStep(1000, 5)).toBe(250)
    expect(niceStep(120, 6)).toBe(25)
    expect(niceStep(60, 3)).toBe(25)
  })
  it('colours advisor bars by worst level present', () => {
    const base = { offset_h: 0, departure: '', best_route_id: 'A', severe_miles: 0, high_miles: 0, no_travel_miles: 0, avg_risk: 0.1, duration_s: 1 }
    expect(optionLevel(base)).toBe('LOW')
    expect(optionLevel({ ...base, avg_risk: 0.6 })).toBe('MODERATE')
    expect(optionLevel({ ...base, high_miles: 3 })).toBe('HIGH')
    expect(optionLevel({ ...base, severe_miles: 1, high_miles: 3 })).toBe('SEVERE')
    expect(optionLevel({ ...base, no_travel_miles: 0.1, severe_miles: 9 })).toBe('NO_TRAVEL')
  })
  it('uses the spec level colours', () => {
    expect(LEVEL_COLOR).toEqual({ LOW: '#2E9E5B', MODERATE: '#E3B505', HIGH: '#F08A24', SEVERE: '#D7263D', NO_TRAVEL: '#6B1E9E' })
  })
})
