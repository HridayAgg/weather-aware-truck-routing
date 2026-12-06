/** Dev-only fetch mock (open the app with ?mock). Shapes follow SPEC.md exactly. */
import type { Checkpoint, HeatmapData, Level, LonLat, PlanRequest, PlanResponse, Route } from '../types'
import { LEVELS } from '../lib/levels'
import { cumulativeMiles, pointAtMile, ownedRanges } from '../lib/geo'

const lvl = (i: number): Level => LEVELS[Math.max(0, Math.min(4, i))]
const band = (v: number, cuts: number[]) => cuts.filter((c) => v >= c).length

function windAt(lon: number, lat: number, hour: number): number {
  const fx = Math.sin((lon + hour * 0.45) * 0.35) * Math.cos(lat * 0.5 + hour * 0.07)
  return Math.max(2, 22 + fx * 24 + Math.sin(hour / 5) * 6)
}
const precip = (lon: number, lat: number, hour: number, k: number) =>
  Math.max(0, Math.sin((lon - hour * 0.35) * 0.5 + k) * Math.cos(lat * 0.7) - 0.35) * 0.9

function curve(a: LonLat, b: LonLat, bend: number): LonLat[] {
  const out: LonLat[] = []
  const n = 120
  for (let i = 0; i <= n; i++) {
    const t = i / n
    const off = Math.sin(Math.PI * t) * bend
    out.push([a[0] + (b[0] - a[0]) * t + off * -(b[1] - a[1]) * 0.18, a[1] + (b[1] - a[1]) * t + off * (b[0] - a[0]) * 0.18])
  }
  return out
}

function makeRoute(req: PlanRequest, id: string, bend: number, speedMph: number): Route {
  const geometry = curve([req.origin.lon, req.origin.lat], [req.destination.lon, req.destination.lat], bend)
  const cum = cumulativeMiles(geometry)
  const dist = cum[cum.length - 1]
  const miles: number[] = []
  for (let m = 0; m < dist; m += req.interval_miles) miles.push(m)
  miles.push(dist)
  const t0 = new Date(req.departure).getTime()
  const cps: Checkpoint[] = miles.map((m, index) => {
    const [lon, lat] = pointAtMile(geometry, cum, m)
    const el = (m / speedMph) * 3600
    const hr = el / 3600
    const w = windAt(lon, lat, hr)
    const rain = precip(lon, lat, hr, 0)
    const snow = precip(lon, lat, hr, 2) * 2
    const wl = band(w, [25, 35, 45, 55])
    const wl2 = req.load_lb > 30000 && w >= 45 ? 4 : req.load_lb > 40000 && w >= 35 ? Math.max(wl, 3) : wl
    const rl = band(rain, [0.1, 0.25, 0.5, 1.0001])
    const sl = band(snow, [0.5, 1, 2, 3.0001])
    const level = lvl(Math.max(wl2, rl, sl))
    return {
      index, mile: m, lat, lon, eta: new Date(t0 + el * 1000).toISOString().replace('.000Z', 'Z'), elapsed_s: el,
      weather: { wind_mph: +w.toFixed(1), gust_mph: +(w * 1.4).toFixed(1), rain_in_hr: +rain.toFixed(2), snow_in_hr: +snow.toFixed(2), temp_f: 30, weather_code: 3 },
      level, factors: { wind: lvl(wl2), rain: lvl(rl), snow: lvl(sl) },
      explanation: [`Wind ${w.toFixed(0)} mph: ${lvl(wl2)}`, rain > 0.02 ? `Rain ${rain.toFixed(2)} in/hr: ${lvl(rl)}` : 'No precipitation'],
      load_rule_applied: wl2 > wl ? `Wind ${w.toFixed(0)} mph + ${req.load_lb} lb load` : null,
      owned_miles: 0,
    }
  })
  const owned = ownedRanges(cps, dist)
  cps.forEach((c, i) => { c.owned_miles = owned[i][1] - owned[i][0] })
  const by: Record<Level, number> = { LOW: 0, MODERATE: 0, HIGH: 0, SEVERE: 0, NO_TRAVEL: 0 }
  let risk = 0
  cps.forEach((c) => { by[c.level] += c.owned_miles; risk += LEVELS.indexOf(c.level) * c.owned_miles })
  const worst = cps.reduce((b, c) => (LEVELS.indexOf(c.level) > LEVELS.indexOf(cps[b].level) ? c.index : b), 0)
  const dur = Math.round((dist / speedMph) * 3600)
  return {
    id, name: id === 'A' ? 'via I-80 / I-76' : id === 'B' ? 'via I-70' : 'via US-34', source: 'valhalla', distance_mi: +dist.toFixed(1), duration_s: dur, driving_s: dur,
    arrival: new Date(t0 + dur * 1000).toISOString().replace('.000Z', 'Z'), geometry,
    summary: { miles_by_level: by, avg_risk: +(risk / dist).toFixed(2), max_level: cps[worst].level, worst_checkpoint_index: worst, rank: 0, sort_key: [by.NO_TRAVEL, by.SEVERE, by.HIGH, risk / dist, dur] },
    checkpoints: cps, rest_stops: [],
  }
}

function plan(req: PlanRequest): PlanResponse {
  const routes = [makeRoute(req, 'A', 0, 58), makeRoute(req, 'B', 2.2, 54), makeRoute(req, 'C', -2.2, 52)]
  const sorted = [...routes].sort((a, b) => {
    for (let i = 0; i < 5; i++) if (a.summary.sort_key[i] !== b.summary.sort_key[i]) return a.summary.sort_key[i] - b.summary.sort_key[i]
    return 0
  })
  sorted.forEach((r, i) => { r.summary.rank = i + 1 })
  const best = sorted[0]
  const options = Array.from({ length: 13 }, (_, k) => {
    const off = k * 2
    const r = makeRoute({ ...req, departure: new Date(new Date(req.departure).getTime() + off * 3600e3).toISOString() }, 'B', 2.2, 54)
    return { offset_h: off, departure: new Date(new Date(req.departure).getTime() + off * 3600e3).toISOString().replace('.000Z', 'Z'), best_route_id: best.id, severe_miles: +r.summary.miles_by_level.SEVERE.toFixed(1), high_miles: +r.summary.miles_by_level.HIGH.toFixed(1), no_travel_miles: +r.summary.miles_by_level.NO_TRAVEL.toFixed(1), avg_risk: r.summary.avg_risk, duration_s: r.duration_s }
  })
  const bo = options.reduce((b, o) => (o.avg_risk < options[b].avg_risk ? options.indexOf(o) : b), 0)
  const sev = best.summary.miles_by_level.SEVERE
  return {
    request: req, generated_at: new Date().toISOString(), routes, recommended_route_id: best.id,
    reasons: [`Route ${best.id} has ${sev.toFixed(0)} Severe miles vs ${routes.filter((r) => r !== best).map((r) => r.summary.miles_by_level.SEVERE.toFixed(0)).join(' and ')} on the others.`],
    advisory: sev > 0 ? { level: 'caution', message: `Route ${best.id} still crosses ${sev.toFixed(0)} Severe miles. Consider the departure advisor.` } : { level: 'clear', message: 'No Severe or No Travel conditions forecast.' },
    departure_advisor: { best_departure_offset_h: options[bo].offset_h, options },
    warnings: [],
  }
}

function heatmap(body: { routes: LonLat[][]; load_lb: number }): HeatmapData {
  const pts = body.routes.flat()
  const lons = pts.map((p) => p[0]), lats = pts.map((p) => p[1])
  const pad = 0.6
  const west = Math.min(...lons) - pad, east = Math.max(...lons) + pad
  const my = (la: number) => Math.log(Math.tan(Math.PI / 4 + (la * Math.PI) / 360))
  const inv = (y: number) => ((2 * Math.atan(Math.exp(y)) - Math.PI / 2) * 180) / Math.PI
  const yN = my(Math.max(...lats) + pad), yS = my(Math.min(...lats) - pad)
  const cols = 22, rows = Math.max(8, Math.round((cols * (yN - yS)) / (((east - west) * Math.PI) / 180)))
  const cells: [number, number][] = []
  const wind: number[][] = [], gust: number[][] = [], rain: number[][] = [], snow: number[][] = [], risk: number[][] = []
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const lon = west + ((c + 0.5) / cols) * (east - west), lat = inv(yN - ((r + 0.5) / rows) * (yN - yS))
    if (!pts.some((p, i) => i % 4 === 0 && Math.hypot((p[0] - lon) * Math.cos((lat * Math.PI) / 180), p[1] - lat) < 0.55)) continue
    cells.push([c, r])
    const w: number[] = [], g: number[] = [], rn: number[] = [], sn: number[] = [], rk: number[] = []
    for (let h = 0; h < 49; h++) {
      const wv = windAt(lon, lat, h), rv = precip(lon, lat, h, 0), sv = precip(lon, lat, h, 2) * 2
      const wl = band(wv, [25, 35, 45, 55])
      const wl2 = body.load_lb > 30000 && wv >= 45 ? 4 : body.load_lb > 40000 && wv >= 35 ? Math.max(wl, 3) : wl
      w.push(+wv.toFixed(1)); g.push(+(wv * 1.4).toFixed(1)); rn.push(+rv.toFixed(3)); sn.push(+sv.toFixed(3))
      rk.push(Math.max(wl2, band(rv, [0.1, 0.25, 0.5, 1.0001]), band(sv, [0.5, 1, 2, 3.0001])))
    }
    wind.push(w); gust.push(g); rain.push(rn); snow.push(sn); risk.push(rk)
  }
  const d = new Date(); d.setUTCMinutes(0, 0, 0)
  return { start_time: d.toISOString().replace('.000Z', 'Z'), hours: 49, grid: { west, south: inv(yS), east, north: inv(yN), cols, rows }, cells, wind, gust, rain, snow, risk }
}

export function installMock(): void {
  const useFixtures = new URLSearchParams(location.search).has('fixtures')
  const real = window.fetch.bind(window)
  const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'Content-Type': 'application/json' } })
  const wait = (ms: number, signal?: AbortSignal) => new Promise<void>((res, rej) => {
    const t = setTimeout(res, ms)
    signal?.addEventListener('abort', () => { clearTimeout(t); rej(new DOMException('Aborted', 'AbortError')) })
  })
  window.fetch = async (input, init) => {
    const raw = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const url = raw.replace(/^\.?\//, '').replace(/^https?:\/\/[^/]+\/(.*\/)?api\//, 'api/')
    if (!url.startsWith('api/')) return real(input, init)
    const signal = init?.signal ?? undefined
    if (url.startsWith('api/plan')) {
      await wait(700, signal)
      if (useFixtures) return json((await import('../fixtures/plan.sample.json')).default)
      return json(plan(JSON.parse(String(init?.body))))
    }
    if (url.startsWith('api/heatmap')) {
      await wait(900, signal)
      if (useFixtures) return json((await import('../fixtures/heatmap.sample.json')).default)
      return json(heatmap(JSON.parse(String(init?.body))))
    }
    if (url.startsWith('api/geocode')) {
      const q = decodeURIComponent(url.split('q=')[1] ?? '')
      await wait(150, signal)
      return json({ results: [{ label: `${q}, Illinois, United States`, lat: 41.88, lon: -87.63 }, { label: `${q} Heights, Colorado, United States`, lat: 39.7, lon: -105 }] })
    }
    if (url.startsWith('api/reverse')) return json({ label: 'Mock address, United States' })
    return json({ error: 'Not found' }, 404)
  }
}
