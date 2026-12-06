/** Time formatting and departure helpers. Pure and unit tested. */

const pad = (n: number): string => String(n).padStart(2, '0')

/** "YYYY-MM-DDTHH:mm" in local time, for <input type="datetime-local">. */
export function toLocalInputValue(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** Next whole hour strictly after `now`. */
export function nextWholeHour(now: Date = new Date()): Date {
  const d = new Date(now.getTime())
  d.setMinutes(0, 0, 0)
  d.setHours(d.getHours() + 1)
  return d
}

/** Parse a datetime-local value as local time and return ISO UTC (no millis). */
export function localInputToUtcIso(value: string): string {
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) throw new Error('Invalid departure time')
  return d.toISOString().replace('.000Z', 'Z')
}

export function utcIsoToLocalInput(iso: string): string {
  return toLocalInputValue(new Date(iso))
}

/** Add whole hours to an ISO timestamp and return ISO UTC. */
export function shiftIso(iso: string, hours: number): string {
  return new Date(new Date(iso).getTime() + hours * 3600_000).toISOString().replace('.000Z', 'Z')
}

/**
 * Departure for an advisor option: current departure shifted by the offset.
 * Prefer the backend-provided option departure, fall back to computing it.
 */
export function departureForOffset(baseIso: string, offsetH: number, optionIso?: string): string {
  return optionIso ?? shiftIso(baseIso, offsetH)
}

const DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

/** "Sat 14:00" in the viewer's local time (24 h). */
export function formatDayTime(d: Date): string {
  return `${DOW[d.getDay()]} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** Slider label: "Sat 14:00 · +6 h" where hour 0 is `startIso`. */
export function formatSliderLabel(startIso: string, hour: number): string {
  const t = new Date(new Date(startIso).getTime() + Math.round(hour) * 3600_000)
  return `${formatDayTime(t)} · +${Math.round(hour)} h`
}

export function formatEta(iso: string): string {
  return formatDayTime(new Date(iso))
}

/** 56693 -> "15 h 45 min", 2400 -> "40 min". */
export function formatDuration(seconds: number): string {
  const totalMin = Math.round(seconds / 60)
  const h = Math.floor(totalMin / 60)
  const m = totalMin % 60
  if (h === 0) return `${m} min`
  return `${h} h ${pad(m)} min`
}

export function formatMiles(mi: number): string {
  return `${mi >= 100 ? Math.round(mi).toLocaleString('en-US') : mi.toFixed(1)} mi`
}

/** Hour (fractional) of an instant relative to the heatmap start, clamped to [0, hours]. */
export function hourFromStart(startIso: string, iso: string, hours = 48): number {
  const h = (new Date(iso).getTime() - new Date(startIso).getTime()) / 3600_000
  return Math.max(0, Math.min(hours, h))
}

const TZ_FMT = new Intl.DateTimeFormat('en-US', { weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZoneName: 'short' })

/** "Sun 14:30 CST" in the viewer's local time zone, with the zone abbreviation. */
export function formatDayTimeTz(d: Date): string {
  const parts = Object.fromEntries(TZ_FMT.formatToParts(d).map((p) => [p.type, p.value]))
  return `${parts.weekday} ${parts.hour}:${parts.minute} ${parts.timeZoneName ?? ''}`.trim()
}

export const formatEtaTz = (iso: string): string => formatDayTimeTz(new Date(iso))

/** "Sun 17:00 – 17:30 CST" (end shows the day too when it differs). */
export function formatRange(startIso: string, endIso: string): string {
  const s = new Date(startIso)
  const e = new Date(endIso)
  const sameDay = s.toDateString() === e.toDateString()
  const tail = sameDay ? formatDayTimeTz(e).split(' ').slice(1).join(' ') : formatDayTimeTz(e)
  return `${formatDayTimeTz(s).replace(/ \S+$/, '')} – ${tail}`
}

/** 1800 -> "30 min", 36000 -> "10 h". */
export function formatRestLength(seconds: number): string {
  return seconds >= 3600 ? `${+(seconds / 3600).toFixed(1)} h` : `${Math.round(seconds / 60)} min`
}
