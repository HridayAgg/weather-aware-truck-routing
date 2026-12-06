import { Autocomplete } from './Autocomplete'
import { SwapIcon } from './Icons'
import type { Place } from '../types'

export interface FormState {
  origin: Place | null
  destination: Place | null
  departure: string // datetime-local value
  load: string
  interval: 10 | 25 | 50
  hos: boolean
}

export const SAMPLES: { label: string; origin: Place; destination: Place }[] = [
  { label: 'Chicago → Denver', origin: { label: 'Chicago, Illinois, United States', lat: 41.8781, lon: -87.6298 }, destination: { label: 'Denver, Colorado, United States', lat: 39.7392, lon: -104.9903 } },
  { label: 'Dallas → Atlanta', origin: { label: 'Dallas, Texas, United States', lat: 32.7767, lon: -96.797 }, destination: { label: 'Atlanta, Georgia, United States', lat: 33.749, lon: -84.388 } },
  { label: 'Seattle → Salt Lake City', origin: { label: 'Seattle, Washington, United States', lat: 47.6062, lon: -122.3321 }, destination: { label: 'Salt Lake City, Utah, United States', lat: 40.7608, lon: -111.891 } },
]

const PRESETS = [10000, 26000, 34000, 45000, 80000]

interface Props {
  form: FormState
  errors: Record<string, string>
  busy: boolean
  onChange: (patch: Partial<FormState>) => void
  onSubmit: () => void
}

export function TripForm({ form, errors, busy, onChange, onSubmit }: Props) {
  const swap = () => onChange({ origin: form.destination, destination: form.origin })
  return (
    <form
      className="trip-form"
      onSubmit={(e) => { e.preventDefault(); onSubmit() }}
      noValidate
    >
      <div className="samples" role="group" aria-label="Try a sample trip">
        <span className="samples-label">Try a sample</span>
        {SAMPLES.map((s) => (
          <button type="button" className="chip" key={s.label} onClick={() => onChange({ origin: s.origin, destination: s.destination })}>
            {s.label}
          </button>
        ))}
      </div>

      <div className="od">
        <div className="od-fields">
          <Autocomplete label="Origin" value={form.origin} error={errors.origin} placeholder="City or address" onChange={(origin) => onChange({ origin })} />
          <Autocomplete label="Destination" value={form.destination} error={errors.destination} placeholder="City or address" onChange={(destination) => onChange({ destination })} />
        </div>
        <button type="button" className="icon-btn swap" onClick={swap} aria-label="Swap origin and destination" title="Swap">
          <SwapIcon />
        </button>
      </div>

      <div className="row2">
        <div className="field">
          <label htmlFor="dep">Departure (your local time)</label>
          <input id="dep" type="datetime-local" value={form.departure} aria-invalid={!!errors.departure} aria-describedby={errors.departure ? 'dep-err' : undefined}
            onChange={(e) => onChange({ departure: e.target.value })} />
          {errors.departure && <p className="field-error" id="dep-err">{errors.departure}</p>}
        </div>
        <div className="field">
          <label htmlFor="load">Load weight (lb)</label>
          <input id="load" type="number" inputMode="numeric" min={0} max={80000} step={500} value={form.load} aria-invalid={!!errors.load_lb}
            aria-describedby={errors.load_lb ? 'load-err' : undefined} onChange={(e) => onChange({ load: e.target.value })} />
          {errors.load_lb && <p className="field-error" id="load-err">{errors.load_lb}</p>}
        </div>
      </div>

      <div className="presets" role="group" aria-label="Load presets">
        {PRESETS.map((p) => (
          <button type="button" key={p} className={`chip small${Number(form.load) === p ? ' on' : ''}`} aria-pressed={Number(form.load) === p} onClick={() => onChange({ load: String(p) })}>
            {p / 1000}k
          </button>
        ))}
      </div>

      <div className="row2 align-end">
        <div className="field">
          <span className="label" id="int-label">Checkpoint every</span>
          <div className="seg" role="radiogroup" aria-labelledby="int-label">
            {([10, 25, 50] as const).map((n) => (
              <button type="button" key={n} role="radio" aria-checked={form.interval === n} className={form.interval === n ? 'on' : ''} onClick={() => onChange({ interval: n })}>
                {n} mi
              </button>
            ))}
          </div>
        </div>
        <div className="field">
          <span className="label" id="hos-label">Hours of Service rest</span>
          <button type="button" role="switch" aria-checked={form.hos} aria-labelledby="hos-label" className={`switch${form.hos ? ' on' : ''}`} onClick={() => onChange({ hos: !form.hos })}>
            <span className="knob" />
            <span className="switch-text">{form.hos ? 'On' : 'Off'}</span>
          </button>
        </div>
      </div>

      <button type="submit" className="primary" disabled={busy}>
        {busy ? 'Planning routes…' : 'Plan routes'}
      </button>
    </form>
  )
}
