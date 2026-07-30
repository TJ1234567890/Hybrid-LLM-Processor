import type { RecentActivityItem } from "../api";

const DESTINATION_COLOR: Record<string, string> = {
  local: "var(--series-local)",
  cloud: "var(--series-cloud)",
  blocked: "var(--series-blocked)",
};

interface Props {
  items: RecentActivityItem[];
}

export function RecentActivityTable({ items }: Props) {
  return (
    <div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: 20 }}>
      <div style={{ color: "var(--text-primary)", fontSize: 14, fontWeight: 600, marginBottom: 12 }}>
        Recent routing decisions
      </div>
      {items.length === 0 ? (
        <div style={{ color: "var(--text-muted)", fontSize: 13 }}>No activity yet -- send a prompt above.</div>
      ) : (
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
          <thead>
            <tr style={{ textAlign: "left", color: "var(--text-muted)", borderBottom: "1px solid var(--gridline)" }}>
              <th style={{ padding: "6px 8px" }}>Time</th>
              <th style={{ padding: "6px 8px" }}>Destination</th>
              <th style={{ padding: "6px 8px" }}>Reason</th>
              <th style={{ padding: "6px 8px" }}>Content</th>
              <th style={{ padding: "6px 8px", textAlign: "right" }}>Latency</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item, i) => (
              <tr key={i} style={{ borderBottom: "1px solid var(--gridline)" }}>
                <td style={{ padding: "6px 8px", color: "var(--text-secondary)", whiteSpace: "nowrap" }}>
                  {new Date(item.timestamp_utc).toLocaleTimeString()}
                </td>
                <td style={{ padding: "6px 8px" }}>
                  <span style={{ color: DESTINATION_COLOR[item.destination] ?? "var(--text-primary)", fontWeight: 600 }}>
                    {item.destination}
                  </span>
                </td>
                <td style={{ padding: "6px 8px", color: "var(--text-secondary)" }} title={item.error ?? undefined}>
                  {item.reason}
                  {item.error && (
                    <span style={{ color: "var(--status-critical)", marginLeft: 6 }} title={item.error}>
                      ⓘ
                    </span>
                  )}
                </td>
                <td style={{ padding: "6px 8px", color: "var(--text-primary)", maxWidth: 320, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {item.redacted_text}
                </td>
                <td style={{ padding: "6px 8px", textAlign: "right", color: "var(--text-secondary)", fontVariantNumeric: "tabular-nums" }}>
                  {item.latency_ms != null ? `${item.latency_ms.toFixed(0)}ms` : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
