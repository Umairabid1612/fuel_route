export interface LatLon {
  lat: number;
  lon: number;
}

export interface Endpoint extends LatLon {
  source?: string;
  label?: string;
  confidence?: number;
  result_type?: string;
  state_code?: string;
}

export interface RouteGeometry {
  type: "LineString" | "MultiLineString" | string;
  coordinates: number[][] | number[][][];
}

export interface OptimizeRequest {
  start: string | LatLon;
  finish: string | LatLon;
  initial_fuel_gallons: number;
  reserve: number;
  corridor_miles: number;
  initial_fuel_price_per_gallon?: string;
}

export interface OptimizedStop {
  stop_number: number;
  station_id: string;
  location_id?: string;
  encounter?: number;
  coordinates: LatLon | null;
  chainage_mi?: string;
  price_usd_per_gallon: string;
  gallons_purchased: string;
  purchase_cost_usd: string;
  purchase_cost_usd_exact?: string;
  route_miles_from_previous: string;
  driving_miles_from_previous: string;
  fuel_on_arrival_gallons: string;
  fuel_on_departure_gallons: string;
  station_name?: string;
  station_address?: string;
}

export interface CandidateStation {
  opis_id: string;
  name: string;
  address: string;
  city: string;
  state: string;
  coordinates: LatLon;
  median_price_usd_per_gallon: string;
  min_price_usd_per_gallon?: string;
  max_price_usd_per_gallon?: string;
  price_observation_count: number;
  distinct_price_count?: number;
  price_ambiguous: boolean;
  chainage_m?: number;
  lateral_m?: number;
  estimated_detour_m: number;
  detour_method?: string;
  detour_verified: boolean;
  projection_ambiguous?: boolean;
  location_source: string;
  match_method: string;
  matcher_version?: string;
}

export interface FuelPlanBody {
  model?: string;
  includes_detours?: boolean;
  feasible?: boolean;
  route_distance_mi?: string;
  detour_miles?: string;
  driving_miles?: string;
  starting_fuel_gallons?: string;
  fuel_consumed_gallons?: string;
  fuel_purchased_gallons?: string;
  remaining_fuel_gallons?: string;
  reserve_gallons?: string;
  total_purchase_expenditure_usd?: string;
  starting_fuel_consumed_gallons?: string;
  initial_fuel_consumed_cost_usd?: string | null;
  estimated_total_fuel_consumed_value_usd?: string | null;
  reason?: string;
  message?: string;
  reachable_mi?: string;
  blocked_at_mi?: string;
}

export interface TripResponse {
  feasible: boolean;
  start?: Endpoint;
  finish?: Endpoint;
  route: {
    distance_m: number;
    duration_s: number;
    mode?: string;
    geometry: RouteGeometry;
    provider?: string;
    source?: string;
    reconciliation_warning?: string | null;
    endpoint_snapping?: {
      start_snap_m?: number;
      finish_snap_m?: number;
      significant_snap?: boolean;
    };
  };
  candidates?: {
    corridor_m?: number;
    count?: number;
    physical_locations?: number;
    ambiguous_locations?: number;
    unresolved_station_ids?: string[];
    stations?: CandidateStation[];
  };
  fuel_plan?: FuelPlanBody;
  optimized_stops?: OptimizedStop[];
  comparison?: {
    baseline_model?: string;
    baseline_purchase_expenditure_usd?: string | null;
    comparable_savings_usd?: string | null;
    savings_note?: string | null;
  };
  assumptions?: {
    tank_capacity_gallons?: string;
    miles_per_gallon?: string;
    monetary_units?: string;
    serialization_note?: string;
  };
  metadata?: {
    routing_provider?: string;
    routing_profile?: string;
    optimizer_methodology?: string;
    optimizer_version?: string;
    response_serializer_version?: string;
    dataset_source_hash_prefix?: string;
    station_matcher_version?: string;
    detour_verification_status?: string;
    coverage?: {
      eligible_candidates?: number;
      unresolved_in_corridor?: number;
    };
    limitations?: string[];
    external_calls?: {
      http_attempts?: number;
      attempts_by_api?: Record<string, number>;
      cache_hits_by_api?: Record<string, number>;
      estimated_credits?: number;
      provider_ms?: number;
      cache_ms?: number;
    };
    timings_ms?: Record<string, number>;
  };
  error?: {
    code?: string;
    message?: string;
    reason?: string;
  };
  map_url?: string;
  plan?: {
    id: string;
    ttl_seconds: number;
    persistent: boolean;
  };
}
