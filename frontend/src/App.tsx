import { useCallback, useEffect, useState } from "react";
import { fetchRecent, fetchSummary, type RecentActivityItem, type SummaryStats } from "./api";
import { StatTile } from "./components/StatTile";
import { DestinationBreakdownChart } from "./components/DestinationBreakdownChart";
import { LatencyChart } from "./components/LatencyChart";
import { CircuitBreakerBadge } from "./components/CircuitBreakerBadge";
import { RecentActivityTable } from "./components/RecentActivityTable";
import { PromptTester } from "./components/PromptTester";

const POLL_INTERVAL_MS = 4000;

export default function App() {
  const [summary, setSummary] = useState<SummaryStats | null>(null);
  const [recent, setRecent] = useState<RecentActivityItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [summaryData, recentData] = await Promise.all([fetchSummary(), fetchRecent(25)]);
      setSummary(summaryData);
      setRecent(recentData);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [refresh]);

  return (
    <div style={{ maxWidth: 1000, margin: "0 auto", padding: "32px 24px" }}>
      <header style={{ marginBottom: 24 }}>
        <h1 style={{ fontSize: 22, margin: 0 }}>Hybrid LLM Processor</h1>
        <p style={{ color: "var(--text-secondary)", margin: "4px 0 0", fontSize: 14 }}>
          Live routing dashboard -- reads directly from the system's own audit trail. Polls every{" "}
          {POLL_INTERVAL_MS / 1000}s.
        </p>
      </header>

      {error && (
        <div style={{ color: "var(--status-critical)", marginBottom: 16, fontSize: 14 }}>
          Couldn't reach the API: {error}. Is the server running (`uvicorn hybrid_llm_processor.api.main:app`)?
        </div>
      )}

      <div style={{ marginBottom: 20 }}>
        <PromptTester onSubmitted={refresh} />
      </div>

      {summary && (
        <>
          <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 20 }}>
            <StatTile label="Total segments" value={summary.total_segments.toLocaleString()} />
            <StatTile
              label="Kept off cloud"
              value={`${(summary.kept_off_cloud_fraction * 100).toFixed(1)}%`}
              sublabel="(local + blocked) / total"
            />
            <StatTile
              label="Estimated savings"
              value={`$${summary.estimated_savings_usd.toFixed(4)}`}
              sublabel={`vs. $${summary.all_cloud_counterfactual_cost_usd.toFixed(4)} all-cloud`}
            />
            <StatTile label="Actual cloud cost" value={`$${summary.actual_cloud_cost_usd.toFixed(4)}`} />
          </div>

          <div style={{ display: "flex", gap: 16, marginBottom: 20 }}>
            <CircuitBreakerBadge arm="Cloud" state={summary.circuit_state_cloud} />
            <CircuitBreakerBadge arm="Local" state={summary.circuit_state_local} />
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, marginBottom: 20 }}>
            <DestinationBreakdownChart
              local={summary.local_count}
              cloud={summary.cloud_count}
              blocked={summary.blocked_count}
            />
            <LatencyChart p50={summary.latency_p50_ms} p95={summary.latency_p95_ms} p99={summary.latency_p99_ms} />
          </div>
        </>
      )}

      <RecentActivityTable items={recent} />
    </div>
  );
}
