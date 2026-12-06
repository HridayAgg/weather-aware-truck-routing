import type { Checkpoint, LonLat } from '../types'

const R_MI = 3958.7613
const rad = (d: number): number => (d * Math.PI) / 180

export function haversineMi(a: LonLat, b: LonLat): number {
  const dLat = rad(b[1] - a[1])
  const dLon = rad(b[0] - a[0])
  const s = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dLon / 2) ** 2
  return 2 * R_MI * Math.asin(Math.min(1, Math.sqrt(s)))
}

/**
 * Cumulative distance along a polyline, rescaled so the last value equals `totalMi`.
 * (Simplified geometry is a little shorter than the routed distance.)
 */
export function cumulativeMiles(line: LonLat[], totalMi?: number): number[] {
  const out = new Array<number>(line.length)
  out[0] = 0
  for (let i = 1; i < line.length; i++) out[i] = out[i - 1] + haversineMi(line[i - 1], line[i])
  const raw = out[out.length - 1]
  if (totalMi && raw > 0) {
    const k = totalMi / raw
    for (let i = 0; i < out.length; i++) out[i] *= k
  }
  return out
}

/** Point at `mile` along the line, linearly interpolated inside a segment. */
export function pointAtMile(line: LonLat[], cum: number[], mile: number): LonLat {
  if (mile <= 0) return line[0]
  const end = cum.length - 1
  if (mile >= cum[end]) return line[end]
  let lo = 0
  let hi = end
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1
    if (cum[mid] <= mile) lo = mid
    else hi = mid
  }
  const span = cum[hi] - cum[lo]
  const t = span > 0 ? (mile - cum[lo]) / span : 0
  return [line[lo][0] + (line[hi][0] - line[lo][0]) * t, line[lo][1] + (line[hi][1] - line[lo][1]) * t]
}

/** Sub-line between two mile marks. */
export function sliceByMile(line: LonLat[], cum: number[], from: number, to: number): LonLat[] {
  const out: LonLat[] = [pointAtMile(line, cum, from)]
  for (let i = 0; i < line.length; i++) if (cum[i] > from && cum[i] < to) out.push(line[i])
  out.push(pointAtMile(line, cum, to))
  return out
}

/** Mile ranges "owned" by each checkpoint: midpoint-to-midpoint. */
export function ownedRanges(checkpoints: Pick<Checkpoint, 'mile'>[], totalMi: number): [number, number][] {
  return checkpoints.map((c, i) => {
    const from = i === 0 ? 0 : (checkpoints[i - 1].mile + c.mile) / 2
    const to = i === checkpoints.length - 1 ? totalMi : (c.mile + checkpoints[i + 1].mile) / 2
    return [from, to]
  })
}

export function boundsOf(lines: LonLat[][]): [LonLat, LonLat] | null {
  let w = Infinity
  let s = Infinity
  let e = -Infinity
  let n = -Infinity
  for (const l of lines)
    for (const [x, y] of l) {
      if (x < w) w = x
      if (x > e) e = x
      if (y < s) s = y
      if (y > n) n = y
    }
  return Number.isFinite(w) ? [[w, s], [e, n]] : null
}
