import { useEffect, useState } from 'react'
import type { DepartureOption, Level } from '../types'
import { LEVEL_COLOR, LEVEL_LABEL } from '../lib/levels'
import { formatDayTime } from '../lib/time'

interface Props {
  options: DepartureOption[]
  bestOffset: number
  currentOffset: number
  busy: boolean
  onUse: (o: DepartureOption) => void
}

const W = 360
const H = 120
const PAD = { l: 8, r: 8, t: 8, b: 22 }

/** Worst level present among the best route's miles at that departure. */
export function optionLevel(o: DepartureOption): Level {
  if (o.no_travel_miles > 0) return 'NO_TRAVEL'
  if (o.severe_miles > 0) return 'SEVERE'
  if (o.high_miles > 0) return 'HIGH'
  return o.avg_risk >= 0.5 ? 'MODERATE' : 'LOW'
}

export function DepartureAdvisor({ options, bestOffset, currentOffset, busy, onUse }: Props) {
  const [sel, setSel] = useState(bestOffset)
  useEffect(() => setSel(bestOffset), [bestOffset, options])
  const chosen = options.find((o) => o.offset_h === sel) ?? options[0]
  if (!options.length || !chosen) return null
  const maxRisk = Math.max(0.5, ...options.map((o) => o.avg_risk))
  const bw = (W - PAD.l - PAD.r) / options.length
  const plotH = H - PAD.t - PAD.b
  const lvl = optionLevel(chosen)
  const isCurrent = chosen.offset_h === currentOffset

  return (
    <section className="advisor" aria-labelledby="adv-h">
      <h3 id="adv-h">Departure advisor</h3>
      <p className="muted small">Average risk of the best route if you leave later. Lower is safer.</p>
      <svg viewBox={`0 0 ${W} ${H}`} className="adv-svg" role="group" aria-label="Average risk by departure offset">
        <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} className="baseline" />
        {options.map((o, i) => {
          const h = Math.max(4, (o.avg_risk / maxRisk) * plotH)
          const bx = PAD.l + i * bw + 3
          const isBest = o.offset_h === bestOffset
          const on = o.offset_h === sel
          return (
            <g
              key={o.offset_h}
              role="button"
              tabIndex={0}
              aria-pressed={on}
              aria-label={`Leave in ${o.offset_h} hours, ${LEVEL_LABEL[optionLevel(o)]}, average risk ${o.avg_risk.toFixed(2)}${isBest ? ', best' : ''}`}
              className={`adv-bar${on ? ' on' : ''}`}
              onClick={() => setSel(o.offset_h)}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSel(o.offset_h) } }}
            >
              <rect x={PAD.l + i * bw} y={PAD.t} width={bw} height={plotH + 2} fill="transparent" />
              <rect x={bx} y={H - PAD.b - h} width={bw - 6} height={h} rx={2} fill={LEVEL_COLOR[optionLevel(o)]} className="bar" />
              {isBest && <rect x={bx - 2} y={H - PAD.b - h - 2} width={bw - 2} height={h + 4} rx={3.5} className="best-ring" />}
              <text x={bx + (bw - 6) / 2} y={H - 7} textAnchor="middle" className="axis">+{o.offset_h}</text>
            </g>
          )
        })}
      </svg>
      <p className="adv-read">
        <b>{chosen.offset_h === 0 ? 'Leave now' : `Leave +${chosen.offset_h} h`}</b>
        {chosen.offset_h === bestOffset && <span className="badge small">Best</span>}
        <span className="muted"> · {formatDayTime(new Date(chosen.departure))} · Route {chosen.best_route_id}</span>
        <br />
        <span className="pill" style={{ ['--c' as string]: LEVEL_COLOR[lvl] }}>{LEVEL_LABEL[lvl]}</span>{' '}
        <span className="muted">
          {chosen.no_travel_miles > 0 ? `${chosen.no_travel_miles.toFixed(1)} No Travel, ` : ''}
          {chosen.severe_miles.toFixed(1)} Severe, {chosen.high_miles.toFixed(1)} High miles · avg {chosen.avg_risk.toFixed(2)}
        </span>
      </p>
      <button type="button" className="secondary" disabled={busy || isCurrent} onClick={() => onUse(chosen)}>
        {isCurrent ? 'Current departure' : 'Use this departure'}
      </button>
    </section>
  )
}
