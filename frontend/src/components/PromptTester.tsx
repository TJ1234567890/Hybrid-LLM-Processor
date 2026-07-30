import { useState } from "react";
import { submitPrompt, type ProcessResponse } from "../api";

interface Props {
  onSubmitted: () => void;
}

const EXAMPLE_PROMPTS = [
  "What's a good recipe for banana bread?",
  "My SSN is 234-56-7890, please help with my taxes.",
  "Design a fault-tolerant distributed job scheduler.",
];

// Same mapping RecentActivityTable uses -- kept as its own copy rather than
// a shared import, matching this codebase's existing pattern of each
// component owning its own small color map (see CircuitBreakerBadge).
const DESTINATION_COLOR: Record<string, string> = {
  local: "var(--series-local)",
  cloud: "var(--series-cloud)",
  blocked: "var(--series-blocked)",
};

function humanizeReason(reason: string): string {
  return reason
    .split(":")
    .map((part) => part.replace(/_/g, " "))
    .join(" — ");
}

export function PromptTester({ onSubmitted }: Props) {
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<ProcessResponse | null>(null);

  async function handleSubmit(text: string) {
    if (!text.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await submitPrompt(text);
      setLastResult(result);
      onSubmitted();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setLastResult(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ background: "var(--surface-1)", border: "1px solid var(--border)", borderRadius: 8, padding: 20 }}>
      <div style={{ color: "var(--text-primary)", fontSize: 14, fontWeight: 600, marginBottom: 12 }}>
        Send a prompt through the router
      </div>
      <div style={{ display: "flex", gap: 8 }}>
        <input
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleSubmit(prompt)}
          placeholder="Type a prompt..."
          style={{
            flex: 1,
            padding: "8px 12px",
            borderRadius: 6,
            border: "1px solid var(--border)",
            background: "var(--page-plane)",
            color: "var(--text-primary)",
            fontSize: 14,
          }}
        />
        <button
          onClick={() => handleSubmit(prompt)}
          disabled={busy}
          style={{
            padding: "8px 16px",
            borderRadius: 6,
            border: "none",
            background: "var(--series-local)",
            color: "#fff",
            fontSize: 14,
            cursor: busy ? "default" : "pointer",
            opacity: busy ? 0.6 : 1,
          }}
        >
          {busy ? "Sending..." : "Send"}
        </button>
      </div>
      <div style={{ marginTop: 10, display: "flex", gap: 8, flexWrap: "wrap" }}>
        {EXAMPLE_PROMPTS.map((example) => (
          <button
            key={example}
            onClick={() => handleSubmit(example)}
            disabled={busy}
            style={{
              padding: "4px 10px",
              borderRadius: 12,
              border: "1px solid var(--border)",
              background: "transparent",
              color: "var(--text-secondary)",
              fontSize: 12,
              cursor: busy ? "default" : "pointer",
            }}
          >
            {example}
          </button>
        ))}
      </div>
      {error && <div style={{ color: "var(--status-critical)", fontSize: 13, marginTop: 8 }}>{error}</div>}

      {lastResult && (
        <div
          style={{
            marginTop: 14,
            paddingTop: 14,
            borderTop: "1px solid var(--border)",
          }}
        >
          <div style={{ color: "var(--text-secondary)", fontSize: 12, marginBottom: 8 }}>
            Routed to {lastResult.segments.length}{" "}
            {lastResult.segments.length === 1 ? "segment" : "segments"}:
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {lastResult.segments.map((segment) => (
              <div key={segment.segment_index}>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    fontSize: 13,
                    color: "var(--text-primary)",
                  }}
                >
                  <span
                    aria-hidden
                    style={{
                      width: 8,
                      height: 8,
                      borderRadius: "50%",
                      background: DESTINATION_COLOR[segment.destination] ?? "var(--text-secondary)",
                      flexShrink: 0,
                    }}
                  />
                  <span style={{ fontWeight: 600, textTransform: "capitalize" }}>
                    {segment.destination}
                  </span>
                  {segment.model && (
                    <span style={{ color: "var(--text-secondary)" }}>({segment.model})</span>
                  )}
                  <span style={{ color: "var(--text-secondary)" }}>
                    — {humanizeReason(segment.reason)}
                  </span>
                  {segment.mean_logprob !== null && (
                    <span style={{ color: "var(--text-secondary)", fontSize: 12 }}>
                      logprob {segment.mean_logprob.toFixed(3)}
                    </span>
                  )}
                </div>
                {/* Each segment is its own independent model call on its own
                    slice of the prompt (this router splits by sensitivity,
                    it doesn't reassemble one conversational reply) -- shown
                    per-segment rather than concatenated, so it isn't
                    misread as a single coherent chat answer. */}
                <div
                  style={{
                    marginLeft: 16,
                    marginTop: 2,
                    paddingLeft: 10,
                    borderLeft: "2px solid var(--border)",
                    fontSize: 13,
                    color: segment.response_text ? "var(--text-primary)" : "var(--status-critical)",
                    whiteSpace: "pre-wrap",
                  }}
                >
                  {segment.response_text ?? segment.error ?? "(no response)"}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
