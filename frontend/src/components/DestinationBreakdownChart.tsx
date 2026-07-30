interface Props {
  local: number;
  cloud: number;
  blocked: number;
}

const ROWS: { key: keyof Props; label: string; colorVar: string }[] = [
  { key: "local", label: "Local", colorVar: "var(--series-local)" },
  { key: "cloud", label: "Cloud", colorVar: "var(--series-cloud)" },
  { key: "blocked", label: "Blocked", colorVar: "var(--series-blocked)" },
];

// Horizontal bar chart, categorical colors assigned in fixed order (never
// cycled/re-ranked), direct value labels since there are only 3 series.
export function DestinationBreakdownChart({ local, cloud, blocked }: Props) {
  const values = { local, cloud, blocked };
  const total = local + cloud + blocked;
  const max = Math.max(1, local, cloud, blocked);

  return (
    <div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: 20 }}>
      <div style={{ color: "var(--text-primary)", fontSize: 14, fontWeight: 600, marginBottom: 12 }}>
        Routing destination breakdown
      </div>
      {ROWS.map((row) => {
        const value = values[row.key];
        const pct = total > 0 ? (value / total) * 100 : 0;
        const widthPct = (value / max) * 100;
        return (
          <div key={row.key} style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 10 }}>
            <div style={{ width: 64, fontSize: 13, color: "var(--text-secondary)" }}>{row.label}</div>
            <div style={{ flex: 1, background: "var(--gridline)", borderRadius: 4, height: 14, position: "relative" }}>
              <div
                style={{
                  width: `${widthPct}%`,
                  background: row.colorVar,
                  height: "100%",
                  borderRadius: 4,
                  transition: "width 0.3s ease",
                }}
              />
            </div>
            <div style={{ width: 90, textAlign: "right", fontSize: 13, color: "var(--text-primary)", fontVariantNumeric: "tabular-nums" }}>
              {value} ({pct.toFixed(0)}%)
            </div>
          </div>
        );
      })}
    </div>
  );
}
