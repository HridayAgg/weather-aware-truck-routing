import { useRef, useState } from 'react'
import type { Checkpoint } from '../types'
import { LEVEL_COLOR, LEVEL_LABEL } from '../lib/levels'
import { formatEta } from '../lib/time'
import { InfoIcon } from './Icons'

const ROW_H = 38
const VIEW_H = 340
const OVERSCAN = 6

interface Props {
  checkpoints: Checkpoint[]
  onFocusPoint: (cp: Checkpoint | null) => void
}

export function CheckpointTable({ checkpoints, onFocusPoint }: Props) {
  const [top, setTop] = useState(0)
  const box = useRef<HTMLDivElement>(null)
  const n = checkpoints.length
  const virtual = n > 150
  const first = virtual ? Math.max(0, Math.floor(top / ROW_H) - OVERSCAN) : 0
  const last = virtual ? Math.min(n, Math.ceil((top + VIEW_H) / ROW_H) + OVERSCAN) : n
  const rows = checkpoints.slice(first, last)

  return (
    <div className="cp-table-wrap">
      <h3>Checkpoints <span className="muted">({n})</span></h3>
      <div
        className="cp-scroll"
        ref={box}
        style={{ maxHeight: VIEW_H }}
        onScroll={virtual ? (e) => setTop(e.currentTarget.scrollTop) : undefined}
        tabIndex={0}
        role="region"
        aria-label="Checkpoint weather table"
      >
        <table className="cp-table">
          <thead>
            <tr>
              <th scope="col">Mile</th>
              <th scope="col">ETA <span className="muted">(local)</span></th>
              <th scope="col">Wind / gust</th>
              <th scope="col">Rain</th>
              <th scope="col">Snow</th>
              <th scope="col">Level</th>
              <th scope="col"><span className="sr-only">Why</span></th>
            </tr>
          </thead>
          <tbody>
            {virtual && first > 0 && <tr aria-hidden="true" style={{ height: first * ROW_H }}><td colSpan={7} /></tr>}
            {rows.map((c) => (
              <tr key={c.index} style={{ height: ROW_H }} onMouseEnter={() => onFocusPoint(c)} onMouseLeave={() => onFocusPoint(null)}>
                <td className="num">{c.mile.toFixed(0)}</td>
                <td>{formatEta(c.eta)}</td>
                <td className="num">{c.weather.wind_mph.toFixed(0)} <span className="muted">/ {c.weather.gust_mph.toFixed(0)}</span></td>
                <td className="num">{c.weather.rain_in_hr.toFixed(2)}</td>
                <td className="num">{c.weather.snow_in_hr.toFixed(2)}</td>
                <td><span className="pill" style={{ ['--c' as string]: LEVEL_COLOR[c.level] }}>{LEVEL_LABEL[c.level]}</span></td>
                <td>
                  <span className="tip" tabIndex={0} aria-label={`Why ${LEVEL_LABEL[c.level]}: ${c.explanation.join('. ')}`} onFocus={() => onFocusPoint(c)} onBlur={() => onFocusPoint(null)}>
                    <InfoIcon width={15} height={15} />
                    <span className="tip-body" role="tooltip">
                      {c.explanation.map((e, i) => <span key={i}>{e}</span>)}
                      {c.load_rule_applied && <span className="tip-rule">{c.load_rule_applied}</span>}
                    </span>
                  </span>
                </td>
              </tr>
            ))}
            {virtual && last < n && <tr aria-hidden="true" style={{ height: (n - last) * ROW_H }}><td colSpan={7} /></tr>}
          </tbody>
        </table>
      </div>
      <p className="muted small">Wind in mph; rain and snow in inches per hour.</p>
    </div>
  )
}
