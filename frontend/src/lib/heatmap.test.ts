import { describe, expect, it } from 'vitest'
import { SCALES, fillFrame, gridCorners, splitHour, upscaleFactor, valueToRgba } from './heatmap'
import type { HeatmapData } from '../types'

const data: HeatmapData = {
  start_time: '2026-12-06T10:00:00Z',
  hours: 3,
  grid: { west: -10, south: 0, east: 10, north: 10, cols: 3, rows: 2 },
  cells: [[0, 0], [2, 1]],
  wind: [[10, 30, 60], [50, 0, 20]],
  gust: [[0, 0, 0], [0, 0, 0]],
  rain: [[0, 0.1, 2], [0.5, 0, 0]],
  snow: [[0, 0, 0], [0, 0, 0]],
  risk: [[0, 1, 4], [3, 0, 0]],
}

describe('valueToRgba', () => {
  it('returns exact stop colours', () => {
    expect(valueToRgba('risk', 0).slice(0, 3)).toEqual([0x2e, 0x9e, 0x5b])
    expect(valueToRgba('risk', 4).slice(0, 3)).toEqual([0x6b, 0x1e, 0x9e])
    expect(valueToRgba('risk', 3).slice(0, 3)).toEqual([0xd7, 0x26, 0x3d])
  })
  it('clamps outside the scale', () => {
    expect(valueToRgba('wind', -5)).toEqual(valueToRgba('wind', 0))
    expect(valueToRgba('wind', 999)).toEqual(valueToRgba('wind', 55))
  })
  it('interpolates linearly between stops', () => {
    const [r, , , a] = valueToRgba('risk', 0.5)
    const lo = SCALES.risk[0], hi = SCALES.risk[1]
    expect(r).toBe(Math.round((lo.rgb[0] + hi.rgb[0]) / 2))
    expect(a).toBe(Math.round(((lo.a + hi.a) / 2) * 255))
  })
  it('dry rain is fully transparent and light rain is visible', () => {
    expect(valueToRgba('rain', 0)[3]).toBe(0)
    expect(valueToRgba('rain', 0.25)[3]).toBeGreaterThan(100)
  })
  it('wind alpha grows with speed', () => {
    expect(valueToRgba('wind', 50)[3]).toBeGreaterThan(valueToRgba('wind', 10)[3])
  })
})

describe('fillFrame', () => {
  it('paints only in-corridor cells and leaves the rest transparent', () => {
    const buf = new Uint8ClampedArray(3 * 2 * 4)
    fillFrame(data, 'risk', 2, buf)
    // cell (0,0) risk 4 -> No Travel purple, opaque-ish
    expect([...buf.slice(0, 3)]).toEqual([0x6b, 0x1e, 0x9e])
    expect(buf[3]).toBeGreaterThan(150)
    // cell (2,1) risk 0 -> index (1*3+2)*4
    const o = (1 * 3 + 2) * 4
    expect([...buf.slice(o, o + 3)]).toEqual([0x2e, 0x9e, 0x5b])
    // an out-of-corridor cell is untouched
    expect([...buf.slice(4, 8)]).toEqual([0, 0, 0, 0])
  })
  it('clears the buffer between frames', () => {
    const buf = new Uint8ClampedArray(24).fill(9)
    fillFrame(data, 'rain', 0, buf)
    expect(buf[7]).toBe(0)
  })
})

describe('splitHour / grid helpers', () => {
  it('splits fractional hours', () => {
    expect(splitHour(3.25, 48)).toEqual({ lo: 3, hi: 4, t: 0.25 })
    expect(splitHour(5, 48)).toEqual({ lo: 5, hi: 5, t: 0 })
    expect(splitHour(-2, 48)).toEqual({ lo: 0, hi: 0, t: 0 })
    expect(splitHour(99, 48)).toEqual({ lo: 48, hi: 48, t: 0 })
    expect(splitHour(NaN, 48).lo).toBe(0)
  })
  it('chooses a bounded upscale factor', () => {
    expect(upscaleFactor(10, 10)).toBe(16)
    expect(upscaleFactor(30, 20)).toBe(12)
    expect(upscaleFactor(400, 300)).toBe(4)
  })
  it('orders corners TL, TR, BR, BL', () => {
    expect(gridCorners(data.grid)).toEqual([[-10, 10], [10, 10], [10, 0], [-10, 0]])
  })
})
