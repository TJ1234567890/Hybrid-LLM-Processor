// Types mirror hybrid_llm_processor/api/schemas.py -- kept hand-in-sync
// rather than code-generated, since the API surface is small and stable.

export interface SummaryStats {
  total_segments: number;
  local_count: number;
  cloud_count: number;
  blocked_count: number;
  local_fraction: number;
  kept_off_cloud_fraction: number;
  actual_cloud_cost_usd: number;
  all_cloud_counterfactual_cost_usd: number;
  estimated_savings_usd: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
  latency_p99_ms: number;
  circuit_state_cloud: "closed" | "open" | "half_open";
  circuit_state_local: "closed" | "open" | "half_open";
}

export interface RecentActivityItem {
  timestamp_utc: string;
  destination: "local" | "cloud" | "blocked";
  reason: string;
  entity_types: string[];
  max_pii_score: number;
  redacted_text: string;
  backend: string | null;
  latency_ms: number | null;
  estimated_cost_usd: number | null;
  error: string | null;
}

export interface SegmentResult {
  segment_index: number;
  is_sensitive: boolean;
  max_pii_score: number;
  entity_types: string[];
  destination: "local" | "cloud" | "blocked";
  reason: string;
  backend: string | null;
  model: string | null;
  response_text: string | null;
  latency_ms: number | null;
  estimated_cost_usd: number | null;
  error: string | null;
  mean_logprob: number | null;
}

export interface ProcessResponse {
  request_id: string;
  segments: SegmentResult[];
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) {
    throw new Error(`${path} returned ${response.status}`);
  }
  return (await response.json()) as T;
}

export function fetchSummary(): Promise<SummaryStats> {
  return getJson<SummaryStats>("/stats/summary");
}

export function fetchRecent(limit = 25): Promise<RecentActivityItem[]> {
  return getJson<RecentActivityItem[]>(`/stats/recent?limit=${limit}`);
}

export async function submitPrompt(prompt: string): Promise<ProcessResponse> {
  const response = await fetch("/process", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt }),
  });
  if (!response.ok) {
    throw new Error(`/process returned ${response.status}`);
  }
  return (await response.json()) as ProcessResponse;
}
