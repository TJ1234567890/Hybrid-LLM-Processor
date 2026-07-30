interface Props {
  p50: number;
  p95: number;
  p99: number;
}

// Ordinal ramp (single sequential hue, light->dark) since these three bars
// are related/ordered (increasingly extreme percentiles of the same
// metric), not independent categorical identities.
const STEPS: { key: keyof Props; label: string; colorVar: string }[] = [
  { key: "p50", label: "p50", colorVar: "var(--seq-300)" },
  { key: "p95", label: "p95", colorVar: "var(--seq-450)" },
  { key: "p99", label: "p99", colorVar: "var(--seq-600)" },
];

export function LatencyChart({ p50, p95, p99 }: Props) {
  const values = { p50, p95, p99 };
  const max = Math.max(1, p50, p95, p99);

  return (
    <div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: 20 }}>
      <div style={{ color: "var(--text-primary)", fontSize: 14, fontWeight: 600, marginBottom: 12 }}>
        Latency percentiles
      </div>
      <div style={{ display: "flex", alignItems: "flex-end", gap: 20 }}>
        {STEPS.map((step) => {
          const value = values[step.key];
          const barHeightPx = Math.max(4, (value / max) * 100);
          return (
            <div key={step.key} style={{ display: "flex", flexDirection: "column", alignItems: "center", flex: 1 }}>
              <div style={{ fontSize: 13, color: "var(--text-primary)", marginBottom: 6, fontVariantNumeric: "tabular-nums" }}>
                {value.toFixed(0)}ms
              </div>
              {/* Fixed-height track so the bar's pixel height is meaningful
                  (a percentage height needs a sized ancestor, which an
                  auto-height flex column doesn't provide). */}
              <div style={{ height: 100, width: "100%", maxWidth: 56, display: "flex", alignItems: "flex-end" }}>
                <div
                  style={{
                    width: "100%",
                    height: barHeightPx,
                    background: step.colorVar,
                    borderRadius: "4px 4px 0 0",
                  }}
                />
              </div>
              <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>{step.label}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
