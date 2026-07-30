import { useState } from "react";
import { submitPrompt } from "../api";

interface Props {
  onSubmitted: () => void;
}

const EXAMPLE_PROMPTS = [
  "What's a good recipe for banana bread?",
  "My SSN is 234-56-7890, please help with my taxes.",
  "Design a fault-tolerant distributed job scheduler.",
];

export function PromptTester({ onSubmitted }: Props) {
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(text: string) {
    if (!text.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await submitPrompt(text);
      onSubmitted();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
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
    </div>
  );
}
