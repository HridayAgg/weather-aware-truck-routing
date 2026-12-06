/** Types mirroring the HaulSafe API (see SPEC.md). */

export type Level = 'LOW' | 'MODERATE' | 'HIGH' | 'SEVERE' | 'NO_TRAVEL'
export type LonLat = [number, number]

export interface Place {
  lat: number
  lon: number
  label: string
}

export interface PlanRequest {
  origin: Place
  destination: Place
  departure: string
  load_lb: number
  interval_miles: 10 | 25 | 50
  hos: boolean
}

export interface Weather {
  wind_mph: number
  gust_mph: number
  rain_in_hr: number
  snow_in_hr: number
  temp_f: number
  weather_code: number
}

export interface Checkpoint {
  index: number
  mile: number
  lat: number
  lon: number
  eta: string
  elapsed_s: number
  weather: Weather
  level: Level
  factors: { wind: Level; rain: Level; snow: Level }
  explanation: string[]
  load_rule_applied: string | null
  owned_miles: number
}

export interface RouteSummary {
  miles_by_level: Record<Level, number>
  avg_risk: number
  max_level: Level
  worst_checkpoint_index: number
  rank: number
  sort_key: number[]
}

export interface RestStop {
  kind: 'break' | 'reset'
  mile: number
  lat: number
  lon: number
  start: string
  end: string
  duration_s: number
}

export interface Route {
  id: string
  name: string
  source: 'valhalla' | 'valhalla-via' | 'osrm'
  distance_mi: number
  duration_s: number
  driving_s: number
  arrival: string
  geometry: LonLat[]
  summary: RouteSummary
  checkpoints: Checkpoint[]
  rest_stops: RestStop[]
}

export interface DepartureOption {
  offset_h: number
  departure: string
  best_route_id: string
  severe_miles: number
  high_miles: number
  no_travel_miles: number
  avg_risk: number
  duration_s: number
}

export interface PlanResponse {
  request: PlanRequest
  generated_at: string
  routes: Route[]
  recommended_route_id: string
  reasons: string[]
  advisory: { level: 'clear' | 'caution' | 'no_travel'; message: string }
  departure_advisor: { best_departure_offset_h: number; options: DepartureOption[] }
  warnings: string[]
}

export interface HeatmapGrid {
  west: number
  south: number
  east: number
  north: number
  cols: number
  rows: number
}

export interface HeatmapData {
  start_time: string
  hours: number
  grid: HeatmapGrid
  cells: [number, number][]
  wind: number[][]
  gust: number[][]
  rain: number[][]
  snow: number[][]
  risk: number[][]
}

export type HeatLayer = 'risk' | 'wind' | 'rain' | 'snow'

export interface GeocodeResult {
  label: string
  lat: number
  lon: number
}
