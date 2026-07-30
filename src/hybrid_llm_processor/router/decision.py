from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from hybrid_llm_processor.llm_clients import LLMResponse

Destination = Literal["local", "cloud", "blocked"]


class RoutingDecision(BaseModel):
    request_id: str
    segment_index: int
    is_sensitive: bool
    max_pii_score: float
    entity_types: list[str]
    destination: Destination
    reason: str
    circuit_state: str | None = None
    response: LLMResponse | None = None
    error: str | None = None
