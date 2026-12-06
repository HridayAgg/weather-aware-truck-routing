import { useEffect, useRef, useState } from 'react'
import type { Level, PlanResponse, RestStop, Route } from '../types'
import { LEVELS, LEVEL_COLOR, LEVEL_LABEL } from '../lib/levels'
import { formatDuration, formatEtaTz, formatMiles, formatRange, formatRestLength } from '../lib/time'
import { AlertIcon, CheckIcon, InfoIcon } from './Icons'

export function StackedBar({ route }: { route: Route }) {
  const m = route.summary.miles_by_level
  const total = LEVELS.reduce((a, l) => a + (m[l] ?? 0), 0) || 1
  const parts = LEVELS.filter((l) => (m[l] ?? 0) > 0.05)
  const desc = parts.map((l) => `${LEVEL_LABEL[l]} ${m[l].toFixed(1)} miles`).join(', ')
  return (
    <div>
      <div className="stack" role="img" aria-label={`Miles by risk level: ${desc}`}>
        {parts.map((l) => (
          <span key={l} style={{ width: `${(m[l] / total) * 100}%`, background: LEVEL_COLOR[l] }} />
        ))}
      </div>
      <ul className="stack-legend">
        {parts.map((l) => (
          <li key={l}>
            <i style={{ background: LEVEL_COLOR[l] }} />
            {LEVEL_LABEL[l]} <b>{m[l] >= 100 ? Math.round(m[l]) : m[l].toFixed(1)}</b> mi
          </li>
        ))}
      </ul>
    </div>
  )
}

interface CardProps {
  route: Route
  selected: boolean
  hovered: boolean
  recommended: boolean
  hos: boolean
  onSelect: () => void
  onHover: (on: boolean) => void
}

export function RouteCard({ route, selected, hovered, recommended, hos, onSelect, onHover }: CardProps) {
  const s = route.summary
  const restS = Math.max(0, route.duration_s - route.driving_s)
  return (
    <button
      type="button"
      className={`route-card${selected ? ' selected' : ''}${hovered ? ' hovered' : ''}`}
      aria-pressed={selected}
      onClick={onSelect}
      onMouseEnter={() => onHover(true)}
      onMouseLeave={() => onHover(false)}
      onFocus={() => onHover(true)}
      onBlur={() => onHover(false)}
    >
      <span className="rc-head">
        <span className="rc-letter">{route.id}</span>
        <span className="rc-name">{route.name}</span>
        {recommended && <span className="badge"><CheckIcon width={12} height={12} /> Recommended</span>}
      </span>
      <span className="rc-meta">
        <span><b>{formatMiles(route.distance_mi)}</b></span>
        <span>{hos ? `${formatDuration(route.duration_s)} total` : formatDuration(route.duration_s)}</span>
        <span>Arrive {formatEtaTz(route.arrival)}</span>
      </span>
      {hos && (
        <span className="rc-hos">
          Drive {formatDuration(route.driving_s)} + rests {formatDuration(restS)}
          {route.rest_stops.length > 0 && ` (${route.rest_stops.length} stop${route.rest_stops.length > 1 ? 's' : ''})`}
        </span>
      )}
      <StackedBar route={route} />
      <span className="rc-foot">
        <span>Avg risk <b>{s.avg_risk.toFixed(2)}</b> / 4</span>
        <span className="pill" style={{ ['--c' as string]: LEVEL_COLOR[s.max_level] }}>Worst: {LEVEL_LABEL[s.max_level]}</span>
      </span>
    </button>
  )
}

function RuleInfo() {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])
  return (
    <div className="popover-wrap" ref={box}>
      <button type="button" className="icon-btn small" aria-expanded={open} aria-controls="rule-pop" aria-label="How the recommendation is chosen" onClick={() => setOpen((o) => !o)}>
        <InfoIcon width={15} height={15} />
      </button>
      {open && (
        <div className="popover" id="rule-pop" role="dialog" aria-label="Recommendation rule">
          <strong>How routes are ranked</strong>
          <p>Fewest No-Travel miles → Severe → High miles → lowest average risk → shortest time.</p>
          <p className="muted small">Each step only breaks ties from the one before. Miles compare to 0.1 and average risk to 0.01. A value on a shared band edge counts in the higher band, except exactly 1.00 in/hr rain and 3.0 in/hr snow, which stay Severe. Loaded trucks face stricter wind rules. See README for the boundary interpretation.</p>
        </div>
      )}
    </div>
  )
}

export function Recommendation({ plan }: { plan: PlanResponse }) {
  const rec = plan.routes.find((r) => r.id === plan.recommended_route_id)
  const lvl = plan.advisory.level
  return (
    <section className="rec" aria-labelledby="rec-h">
      <div className={`advisory ${lvl}`} role={lvl === 'clear' ? 'status' : 'alert'}>
        {lvl === 'clear' ? <CheckIcon /> : <AlertIcon />}
        <div>
          <strong>{lvl === 'clear' ? 'Clear' : lvl === 'caution' ? 'Caution' : 'No-travel warning'}</strong>
          <p>{plan.advisory.message}</p>
        </div>
      </div>
      <div className="rec-head">
        <h2 id="rec-h" className="rec-title">
          Recommended: <span>Route {plan.recommended_route_id}{rec ? ` · ${rec.name}` : ''}</span>
        </h2>
        <RuleInfo />
      </div>
      <ul className="reasons">
        {plan.reasons.map((r, i) => <li key={i}>{r}</li>)}
      </ul>
      {plan.warnings.map((w, i) => (
        <p className="warn" key={i}><AlertIcon width={14} height={14} /> {w}</p>
      ))}
    </section>
  )
}

export function ResultsSkeleton() {
  return (
    <div className="skeleton-wrap" aria-hidden="true">
      <div className="sk sk-banner" />
      <div className="sk sk-line w60" />
      <div className="sk sk-line w80" />
      {[0, 1, 2].map((i) => <div className="sk sk-card" key={i} />)}
    </div>
  )
}

export function EmptyState() {
  return (
    <div className="empty">
      <h2>Plan a load around the weather</h2>
      <p>HaulSafe finds up to three truck-legal routes and checks the forecast at every checkpoint, at the time your truck will be there.</p>
      <ol>
        <li>Pick an origin and destination, or choose a sample trip above. You can also click the map.</li>
        <li>Set departure and load weight. Heavier loads face stricter wind rules.</li>
        <li>Compare routes by miles at each risk level, then scrub the 48 hour weather map.</li>
      </ol>
      <ul className="legend-inline" aria-label="Risk levels">
        {(['LOW', 'MODERATE', 'HIGH', 'SEVERE', 'NO_TRAVEL'] as Level[]).map((l) => (
          <li key={l}><i style={{ background: LEVEL_COLOR[l] }} />{LEVEL_LABEL[l]}</li>
        ))}
      </ul>
    </div>
  )
}

export function RestList({ stops, onFocus }: { stops: RestStop[]; onFocus: (s: RestStop | null) => void }) {
  if (!stops.length) return null
  return (
    <div className="rest-list">
      <h3>Rest stops <span className="muted">({stops.length})</span></h3>
      <ul>
        {stops.map((r, i) => (
          <li key={i} tabIndex={0} onMouseEnter={() => onFocus(r)} onMouseLeave={() => onFocus(null)} onFocus={() => onFocus(r)} onBlur={() => onFocus(null)}>
            <span className={`rest-glyph ${r.kind}`} aria-hidden="true">{r.kind === 'break' ? 'P' : 'Z'}</span>
            <span>
              <b>{r.kind === 'break' ? '30 min break' : '10 h off-duty reset'}</b> at mile {r.mile.toFixed(0)}
              <br />
              <span className="muted">{formatRange(r.start, r.end)} · {formatRestLength(r.duration_s)}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}
