import { useEffect, useMemo, useRef, useState } from 'react'
import type { Route } from '../types'
import { LEVELS, LEVEL_COLOR, LEVEL_LABEL, levelIndex } from '../lib/levels'
import { ownedRanges } from '../lib/geo'
import { formatEtaTz } from '../lib/time'

interface Props {
  route: Route
  onScrub: (mile: number | null) => void
}

const H = 184
const M = { l: 62, r: 14, t: 10, b: 38 }

export function niceStep(span: number, target: number): number {
  const raw = span / Math.max(1, target)
  const pow = 10 ** Math.floor(Math.log10(raw))
  const f = raw / pow
  return (f < 1.5 ? 1 : f < 3.5 ? 2.5 : f < 7.5 ? 5 : 10) * pow
}

export function RiskChart({ route, onScrub }: Props) {
  const wrap = useRef<HTMLDivElement>(null)
  const [W, setW] = useState(360)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)
  const [showWind, setShowWind] = useState(true)
  const [showPrecip, setShowPrecip] = useState(false)

  useEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setW(Math.max(260, Math.round(e.contentRect.width))))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const total = route.distance_mi
  const cps = route.checkpoints
  const x = (mile: number) => M.l + (mile / total) * (W - M.l - M.r)
  const innerH = H - M.t - M.b
  const bandY = (lvl: number) => M.t + innerH - ((lvl + 1) / 5) * innerH

  const ranges = useMemo(() => ownedRanges(cps, total), [cps, total])
  const maxWind = useMemo(() => Math.max(40, ...cps.map((c) => c.weather.gust_mph)), [cps])
  const maxPrecip = useMemo(() => Math.max(0.2, ...cps.map((c) => c.weather.rain_in_hr + c.weather.snow_in_hr)), [cps])
  const windPath = useMemo(
    () => cps.map((c, i) => `${i ? 'L' : 'M'}${x(c.mile).toFixed(1)} ${(M.t + innerH - (c.weather.wind_mph / maxWind) * innerH).toFixed(1)}`).join(''),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [cps, W, maxWind],
  )
  const precipPath = useMemo(
    () => cps.map((c, i) => `${i ? 'L' : 'M'}${x(c.mile).toFixed(1)} ${(M.t + innerH - ((c.weather.rain_in_hr + c.weather.snow_in_hr) / maxPrecip) * innerH).toFixed(1)}`).join(''),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [cps, W, maxPrecip],
  )
  const step = niceStep(total, Math.floor((W - M.l - M.r) / 80))
  const ticks: number[] = []
  for (let m = 0; m <= total; m += step) if (x(total) - x(m) >= 26 || m === 0) ticks.push(m)

  const setIdx = (i: number | null) => {
    setHoverIdx(i)
    onScrub(i === null ? null : cps[i].mile)
  }
  const nearest = (clientX: number, rect: DOMRect): number => {
    const mile = ((clientX - rect.left - M.l) / (rect.width - M.l - M.r)) * total
    let best = 0
    for (let i = 1; i < cps.length; i++) if (Math.abs(cps[i].mile - mile) < Math.abs(cps[best].mile - mile)) best = i
    return best
  }
  const hov = hoverIdx !== null ? cps[hoverIdx] : null
  const worst = cps[route.summary.worst_checkpoint_index]

  return (
    <div className="chart" ref={wrap}>
      <div className="chart-head">
        <h3>Risk along the route</h3>
        <div className="chart-toggles">
          <label><input type="checkbox" checked={showWind} onChange={(e) => setShowWind(e.target.checked)} /> Wind</label>
          <label><input type="checkbox" checked={showPrecip} onChange={(e) => setShowPrecip(e.target.checked)} /> Precip</label>
        </div>
      </div>
      <svg
        width={W}
        height={H}
        viewBox={`0 0 ${W} ${H}`}
        role="application"
        tabIndex={0}
        aria-label={`Risk by mile for route ${route.id}. Use left and right arrow keys to move between checkpoints.`}
        onPointerMove={(e) => setIdx(nearest(e.clientX, e.currentTarget.getBoundingClientRect()))}
        onPointerLeave={() => setIdx(null)}
        onBlur={() => setIdx(null)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowRight') { e.preventDefault(); setIdx(Math.min(cps.length - 1, (hoverIdx ?? -1) + 1)) }
          else if (e.key === 'ArrowLeft') { e.preventDefault(); setIdx(Math.max(0, (hoverIdx ?? 1) - 1)) }
          else if (e.key === 'Escape') setIdx(null)
        }}
      >
        {LEVELS.map((l) => (
          <g key={l}>
            <line x1={M.l} x2={W - M.r} y1={bandY(levelIndex(l))} y2={bandY(levelIndex(l))} className="grid" />
            <text x={M.l - 6} y={bandY(levelIndex(l)) + 11} textAnchor="end" className="axis">{LEVEL_LABEL[l]}</text>
          </g>
        ))}
        {cps.map((c, i) => {
          const [a, b] = ranges[i]
          const top = bandY(levelIndex(c.level))
          return <rect key={c.index} x={x(a)} y={top} width={Math.max(1, x(b) - x(a) + 0.6)} height={M.t + innerH - top} fill={LEVEL_COLOR[c.level]} opacity={hoverIdx === null || hoverIdx === i ? 0.92 : 0.55} />
        })}
        {showWind && <path d={windPath} className="line wind" />}
        {showPrecip && <path d={precipPath} className="line precip" />}
        <line x1={M.l} x2={W - M.r} y1={M.t + innerH} y2={M.t + innerH} className="baseline" />
        {ticks.map((t) => (
          <text key={t} x={x(t)} y={H - 20} textAnchor={t === 0 ? 'start' : 'middle'} className="axis">{Math.round(t).toLocaleString('en-US')}</text>
        ))}
        <text x={(M.l + W - M.r) / 2} y={H - 4} textAnchor="middle" className="axis caption">Miles from origin</text>
        {hov && (
          <g>
            <line x1={x(hov.mile)} x2={x(hov.mile)} y1={M.t} y2={M.t + innerH} className="scrub" />
            <circle cx={x(hov.mile)} cy={bandY(levelIndex(hov.level))} r={4.5} fill="#111827" stroke="#fff" strokeWidth={2} />
          </g>
        )}
      </svg>
      <p className="chart-read" aria-live="polite">
        {hov ? (
          <>
            <b>Mile {hov.mile.toFixed(0)}</b> · {formatEtaTz(hov.eta)} · <span style={{ color: 'var(--text)' }}>{LEVEL_LABEL[hov.level]}</span> · wind {hov.weather.wind_mph.toFixed(0)} mph · rain {hov.weather.rain_in_hr.toFixed(2)} · snow {hov.weather.snow_in_hr.toFixed(2)} in/hr
          </>
        ) : worst ? (
          <>Worst point: mile {worst.mile.toFixed(0)}, {LEVEL_LABEL[worst.level]}. Hover or use arrow keys to inspect; the map marker follows.</>
        ) : null}
      </p>
    </div>
  )
}
