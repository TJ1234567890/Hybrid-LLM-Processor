interface StatTileProps {
  label: string;
  value: string;
  sublabel?: string;
}

// A single headline number -- per the dataviz guidance, sometimes the
// right answer isn't a chart at all.
export function StatTile({ label, value, sublabel }: StatTileProps) {
  return (
    <div
      style={{
        background: "var(--surface-1)",
        border: "1px solid var(--border)",
        borderRadius: 8,
        padding: "16px 20px",
        minWidth: 160,
      }}
    >
      <div style={{ color: "var(--text-muted)", fontSize: 12, textTransform: "uppercase", letterSpacing: 0.4 }}>
        {label}
      </div>
      <div style={{ color: "var(--text-primary)", fontSize: 28, fontWeight: 600, marginTop: 4 }}>{value}</div>
      {sublabel && (
        <div style={{ color: "var(--text-secondary)", fontSize: 13, marginTop: 2 }}>{sublabel}</div>
      )}
    </div>
  );
}
