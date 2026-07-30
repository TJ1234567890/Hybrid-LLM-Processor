type CircuitState = "closed" | "open" | "half_open";

const STATE_INFO: Record<CircuitState, { color: string; icon: string; label: string }> = {
  closed: { color: "var(--status-good)", icon: "●", label: "Closed (healthy)" },
  open: { color: "var(--status-critical)", icon: "■", label: "Open (tripped)" },
  half_open: { color: "var(--status-warning)", icon: "▲", label: "Half-open (testing)" },
};

interface Props {
  arm: "Cloud" | "Local";
  state: CircuitState;
}

// Status color + icon + label together -- never color alone, per the
// dataviz guidance for status indicators.
export function CircuitBreakerBadge({ arm, state }: Props) {
  const info = STATE_INFO[state] ?? STATE_INFO.closed;
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 8,
        background: "var(--surface-1)",
        border: "1px solid var(--border)",
        borderRadius: 8,
        padding: "10px 16px",
      }}
    >
      <span style={{ color: info.color, fontSize: 12 }}>{info.icon}</span>
      <span style={{ fontSize: 13, color: "var(--text-secondary)" }}>{arm} circuit:</span>
      <span style={{ fontSize: 13, color: "var(--text-primary)", fontWeight: 600 }}>{info.label}</span>
    </div>
  );
}
