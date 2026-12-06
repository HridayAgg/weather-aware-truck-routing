import type { GeocodeResult, HeatmapData, LonLat, PlanRequest, PlanResponse } from './types'

export class ApiError extends Error {
  field?: string
  status: number
  constructor(message: string, status: number, field?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.field = field
  }
}

export const isAbort = (e: unknown): boolean => e instanceof DOMException && e.name === 'AbortError'

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, {
      ...init,
      headers: { Accept: 'application/json', ...(init.body ? { 'Content-Type': 'application/json' } : {}) },
    })
  } catch (e) {
    if (isAbort(e)) throw e
    throw new ApiError('Cannot reach the HaulSafe server. Check your connection and try again.', 0)
  }
  const text = await res.text()
  let body: unknown = null
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    body = null
  }
  if (!res.ok) {
    const b = body as { error?: string; field?: string } | null
    throw new ApiError(b?.error ?? `Request failed (${res.status}).`, res.status, b?.field)
  }
  return body as T
}

/** One in-flight request per key; starting a new one aborts the stale one. */
export class Canceller {
  private ctl: AbortController | null = null
  next(): AbortSignal {
    this.ctl?.abort()
    this.ctl = new AbortController()
    return this.ctl.signal
  }
  cancel(): void {
    this.ctl?.abort()
    this.ctl = null
  }
}

export const planRoutes = (req: PlanRequest, signal?: AbortSignal): Promise<PlanResponse> =>
  request<PlanResponse>('api/plan', { method: 'POST', body: JSON.stringify(req), signal })

export const fetchHeatmap = (routes: LonLat[][], load_lb: number, signal?: AbortSignal): Promise<HeatmapData> =>
  request<HeatmapData>('api/heatmap', { method: 'POST', body: JSON.stringify({ routes, load_lb }), signal })

export const geocode = async (q: string, signal?: AbortSignal): Promise<GeocodeResult[]> =>
  (await request<{ results: GeocodeResult[] }>(`api/geocode?q=${encodeURIComponent(q)}`, { signal })).results

export const reverseGeocode = async (lat: number, lon: number, signal?: AbortSignal): Promise<string> =>
  (await request<{ label: string }>(`api/reverse?lat=${lat}&lon=${lon}`, { signal })).label
