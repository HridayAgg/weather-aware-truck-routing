import type { HeatLayer, HeatmapData } from '../types'
import { LEVEL_COLOR } from './levels'

/** A colour stop of a layer scale: value, RGB and alpha (0..1). */
export interface Stop {
  v: number
  rgb: [number, number, number]
  a: number
}

export const hexToRgb = (hex: string): [number, number, number] => {
  const n = parseInt(hex.replace('#', ''), 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}

const stop = (v: number, hex: string, a: number): Stop => ({ v, rgb: hexToRgb(hex), a })

export const SCALES: Record<HeatLayer, Stop[]> = {
  risk: [
    stop(0, LEVEL_COLOR.LOW, 0.2),
    stop(1, LEVEL_COLOR.MODERATE, 0.52),
    stop(2, LEVEL_COLOR.HIGH, 0.6),
    stop(3, LEVEL_COLOR.SEVERE, 0.64),
    stop(4, LEVEL_COLOR.NO_TRAVEL, 0.72),
  ],
  wind: [
    stop(0, LEVEL_COLOR.LOW, 0.1),
    stop(15, LEVEL_COLOR.LOW, 0.24),
    stop(25, LEVEL_COLOR.MODERATE, 0.5),
    stop(35, LEVEL_COLOR.HIGH, 0.58),
    stop(45, LEVEL_COLOR.SEVERE, 0.64),
    stop(55, LEVEL_COLOR.NO_TRAVEL, 0.72),
  ],
  rain: [
    stop(0, '#8DBDEB', 0),
    stop(0.02, '#8DBDEB', 0.22),
    stop(0.1, '#5B9BE0', 0.5),
    stop(0.25, '#3B74D1', 0.6),
    stop(0.5, '#2A4FB8', 0.68),
    stop(1, '#1E2F8F', 0.76),
  ],
  snow: [
    stop(0, '#BFE6EC', 0),
    stop(0.1, '#A5DCE6', 0.32),
    stop(0.5, '#5CC3D6', 0.5),
    stop(1, '#2AA3C0', 0.6),
    stop(2, '#1B7C9C', 0.68),
    stop(3, '#14566F', 0.76),
  ],
}

export const LAYER_META: Record<HeatLayer, { label: string; unit: string; ticks: number[]; fmt: (v: number) => string }> = {
  risk: { label: 'Risk', unit: '', ticks: [0, 1, 2, 3, 4], fmt: (v) => ['Low', 'Moderate', 'High', 'Severe', 'No Travel'][v] ?? '' },
  wind: { label: 'Wind', unit: 'mph', ticks: [0, 25, 35, 45, 55], fmt: (v) => String(v) },
  rain: { label: 'Rain', unit: 'in/hr', ticks: [0, 0.1, 0.25, 0.5, 1], fmt: (v) => String(v) },
  snow: { label: 'Snow', unit: 'in/hr', ticks: [0, 0.5, 1, 2, 3], fmt: (v) => String(v) },
}

/** Piecewise-linear value -> RGBA (0..255 for rgb and alpha). Clamps outside the stop range. */
export function valueToRgba(layer: HeatLayer, value: number): [number, number, number, number] {
  const s = SCALES[layer]
  const first = s[0]
  const last = s[s.length - 1]
  if (!(value > first.v)) return [...first.rgb, Math.round(first.a * 255)]
  if (value >= last.v) return [...last.rgb, Math.round(last.a * 255)]
  let i = 1
  while (s[i].v < value) i++
  const lo = s[i - 1]
  const hi = s[i]
  const t = (value - lo.v) / (hi.v - lo.v)
  return [
    Math.round(lo.rgb[0] + (hi.rgb[0] - lo.rgb[0]) * t),
    Math.round(lo.rgb[1] + (hi.rgb[1] - lo.rgb[1]) * t),
    Math.round(lo.rgb[2] + (hi.rgb[2] - lo.rgb[2]) * t),
    Math.round((lo.a + (hi.a - lo.a) * t) * 255),
  ]
}

export const seriesOf = (data: HeatmapData, layer: HeatLayer): number[][] => data[layer]

/**
 * Fill an RGBA buffer (cols*rows*4) for one hour of one layer.
 * Cells outside the corridor stay fully transparent.
 */
export function fillFrame(data: HeatmapData, layer: HeatLayer, hour: number, out: Uint8ClampedArray): void {
  const { cols } = data.grid
  out.fill(0)
  const series = seriesOf(data, layer)
  for (let i = 0; i < data.cells.length; i++) {
    const [c, r] = data.cells[i]
    const v = series[i]?.[hour]
    if (v === undefined || v === null) continue
    const [R, G, B, A] = valueToRgba(layer, v)
    const o = (r * cols + c) * 4
    out[o] = R
    out[o + 1] = G
    out[o + 2] = B
    out[o + 3] = A
  }
}

/** Upscale factor so the longest side lands near `target` px, bounded to [4, 16]. */
export function upscaleFactor(cols: number, rows: number, target = 360): number {
  return Math.max(4, Math.min(16, Math.floor(target / Math.max(cols, rows, 1))))
}

/** Image corner coordinates for MapLibre (TL, TR, BR, BL). */
export function gridCorners(g: HeatmapData['grid']): [[number, number], [number, number], [number, number], [number, number]] {
  return [
    [g.west, g.north],
    [g.east, g.north],
    [g.east, g.south],
    [g.west, g.south],
  ]
}

/** Clamp a fractional hour into [0, maxHour] and split into floor/ceil/blend. */
export function splitHour(hour: number, maxHour: number): { lo: number; hi: number; t: number } {
  const h = Math.max(0, Math.min(maxHour, Number.isFinite(hour) ? hour : 0))
  const lo = Math.floor(h)
  const hi = Math.min(maxHour, Math.ceil(h))
  return { lo, hi, t: hi === lo ? 0 : h - lo }
}

/**
 * Smoothed frame bitmaps. Each frame is rendered once into an offscreen canvas:
 * the cols x rows pixel field is bilinearly upscaled (with a light blur so the field
 * reads as continuous and the corridor edge feathers). Frames are built on demand and
 * pre-built in small idle chunks per layer, so nothing is rendered while scrubbing.
 */
export class FrameCache {
  readonly data: HeatmapData
  readonly width: number
  readonly height: number
  private readonly scale: number
  private readonly small: HTMLCanvasElement
  private readonly smallCtx: CanvasRenderingContext2D
  private readonly buf: ImageData
  private frames = new Map<HeatLayer, (HTMLCanvasElement | undefined)[]>()
  private cancelled = false

  constructor(data: HeatmapData) {
    this.data = data
    const { cols, rows } = data.grid
    this.scale = upscaleFactor(cols, rows)
    this.width = cols * this.scale
    this.height = rows * this.scale
    this.small = document.createElement('canvas')
    this.small.width = cols
    this.small.height = rows
    this.smallCtx = this.small.getContext('2d', { willReadFrequently: false })!
    this.buf = this.smallCtx.createImageData(cols, rows)
  }

  get maxHour(): number {
    return this.data.hours - 1
  }

  frame(layer: HeatLayer, hour: number): HTMLCanvasElement {
    let arr = this.frames.get(layer)
    if (!arr) {
      arr = new Array(this.data.hours)
      this.frames.set(layer, arr)
    }
    const h = Math.max(0, Math.min(this.maxHour, hour))
    let c = arr[h]
    if (!c) {
      c = this.render(layer, h)
      arr[h] = c
    }
    return c
  }

  private render(layer: HeatLayer, hour: number): HTMLCanvasElement {
    fillFrame(this.data, layer, hour, this.buf.data)
    this.smallCtx.putImageData(this.buf, 0, 0)
    const out = document.createElement('canvas')
    out.width = this.width
    out.height = this.height
    const ctx = out.getContext('2d')!
    ctx.imageSmoothingEnabled = true
    ctx.imageSmoothingQuality = 'high'
    if ('filter' in ctx) ctx.filter = `blur(${(this.scale * 0.6).toFixed(1)}px)`
    ctx.drawImage(this.small, 0, 0, this.width, this.height)
    return out
  }

  /** Pre-render every frame of a layer in small chunks so the main thread stays responsive. */
  prebuild(layer: HeatLayer, perChunk = 6): void {
    let h = 0
    const step = () => {
      if (this.cancelled) return
      const end = Math.min(this.data.hours, h + perChunk)
      for (; h < end; h++) this.frame(layer, h)
      if (h < this.data.hours) schedule(step)
    }
    schedule(step)
  }

  dispose(): void {
    this.cancelled = true
    this.frames.clear()
  }
}

const schedule = (fn: () => void): void => {
  const w = window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number }
  if (w.requestIdleCallback) w.requestIdleCallback(fn, { timeout: 200 })
  else setTimeout(fn, 16)
}
