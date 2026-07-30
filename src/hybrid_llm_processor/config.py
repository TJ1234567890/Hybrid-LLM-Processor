"""Central configuration. All tunables live here so thresholds can be changed
without hunting through the codebase, and so the audit trail can record which
config produced a given routing decision.
"""

from __future__ import annotations

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Curated entity set: high-stakes identifiers worth forcing local, not Presidio's
# full ~30-entity default list. Broader lists trade recall for a lot of noisy
# low-value flags (e.g. DATE_TIME, URL) that would push most prompts local and
# defeat the point of a hybrid router.
DEFAULT_PII_ENTITIES: list[str] = [
    "PERSON",
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "US_SSN",
    "CREDIT_CARD",
    "IBAN_CODE",
    "US_BANK_NUMBER",
    "US_PASSPORT",
    "LOCATION",
    "IP_ADDRESS",
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HLP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Local model (Ollama) ---
    ollama_host: str = "http://localhost:11434"
    # Qwen3 14B, not a LLaMA variant -- see DECISIONS.md, "Local model: Qwen3 14B,
    # not LLaMA" for why (researched-best pick for this machine's 16GB-VRAM GPU;
    # a LLaMA model works identically here, just a config change, if literal
    # resume-wording consistency matters more than the researched-best option).
    ollama_model: str = "qwen3:14b"
    # 60s, not 30s: a 14B model's first call after the server starts pays a
    # real cold-load-into-VRAM cost on top of generation time; measure the
    # actual figure once Qwen3 14B is running and tighten this back down if
    # it's overly generous (see reports/ once that measurement exists).
    ollama_timeout_s: float = 60.0
    max_concurrent_local_calls: int = 4  # mirrors OLLAMA_NUM_PARALLEL; see DECISIONS.md

    # --- Cloud model ---
    # Deliberately unset until the money-gate conversation happens (see DECISIONS.md,
    # "Cloud LLM provider: not yet chosen"). Router must treat cloud_provider is None
    # as "cloud arm unavailable" and route everything local, not crash or guess.
    cloud_provider: str | None = None
    cloud_model: str | None = None
    cloud_api_key: SecretStr | None = None
    cloud_timeout_s: float = 20.0
    max_concurrent_cloud_calls: int = 8
    cloud_calls_per_minute: int = 60

    # --- PII / sensitivity detection ---
    pii_entities: list[str] = Field(default_factory=lambda: list(DEFAULT_PII_ENTITIES))
    pii_min_return_score: float = 0.0  # detector returns everything above this...
    pii_route_local_threshold: float = 0.4  # ...router forces local above this

    # --- Circuit breaker (cloud arm) ---
    circuit_breaker_failure_threshold: int = 5
    circuit_breaker_window_s: float = 60.0
    circuit_breaker_reset_timeout_s: float = 30.0

    # --- Circuit breaker (local arm) ---
    # Shorter window/reset than the cloud breaker: a local model coming back
    # (e.g. Ollama restarted) should be retried sooner than a flaky cloud API.
    local_circuit_breaker_failure_threshold: int = 3
    local_circuit_breaker_window_s: float = 30.0
    local_circuit_breaker_reset_timeout_s: float = 15.0

    # --- Complexity-aware routing (scope expansion, off by default) ---
    # See DECISIONS.md, "Complexity-aware routing." Off by default so it can
    # never change already-validated default routing behavior; a deployer
    # opts in after confirming the classifier's accuracy on their own traffic.
    enable_complexity_routing: bool = False

    # --- Quality-escalation cascade (scope expansion, off by default) ---
    # See DECISIONS.md, "Quality-check-and-escalate cascade." A second,
    # independent cost/quality optimization layered on top of complexity
    # routing: when a non-sensitive, local-first segment's own answer comes
    # back with low token-level confidence (via Ollama's real logprobs, see
    # OllamaClient/QualityAssessor), escalate it to the cloud arm instead of
    # accepting a weak answer just because it was cheap. Off by default for
    # the same reason enable_complexity_routing is: it must never change
    # already-validated default behavior until a deployer opts in. Also
    # structurally cannot affect sensitivity-forced-local segments -- see
    # HybridRouter._route_local_first, the only call site this ever runs in.
    enable_quality_escalation: bool = False
    quality_escalation_mean_logprob_threshold: float = -1.0

    # --- Audit trail ---
    audit_db_path: str = "data/audit.db"

    # --- Rate limiting ---
    max_concurrent_requests: int = 32


settings = Settings()
