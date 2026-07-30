"""The routing engine: detect -> segment -> route each segment -> call the
chosen backend -> audit. The only path that reaches the cloud client is the
one where every guardrail explicitly agreed; every other path (detector
error, PII above threshold, no cloud configured, circuit open, rate/
concurrency exhausted, cloud call failure) resolves to local or blocked --
there is no default/fallthrough path that sends to cloud.
"""

from __future__ import annotations

import asyncio
import uuid

from hybrid_llm_processor.complexity import TaskComplexityClassifier
from hybrid_llm_processor.detector import DetectionError, PiiDetector
from hybrid_llm_processor.guardrails import (
    AuditRecord,
    AuditTrail,
    CircuitBreaker,
    CircuitOpenError,
    CloudResourceGuard,
    ResourceExhaustedError,
)
from hybrid_llm_processor.llm_clients import LLMClient, LLMResponse, ModelUnavailableError
from hybrid_llm_processor.quality import assess_quality
from hybrid_llm_processor.router.decision import RoutingDecision
from hybrid_llm_processor.router.segmenter import Segment, segment_prompt

REASON_EMPTY_SEGMENT = "empty_segment"
REASON_DETECTOR_ERROR = "detector_error_fail_closed"
REASON_PII_DETECTED = "pii_detected_above_threshold"
REASON_NO_CLOUD_CONFIGURED = "cloud_arm_not_configured"
REASON_LOCAL_UNAVAILABLE = "local_model_unavailable"
REASON_ROUTED_CLOUD = "low_sensitivity_routed_cloud"
REASON_CLOUD_FAILED_FALLBACK_LOCAL = "cloud_failed_fallback_local"
REASON_CLOUD_AND_LOCAL_FAILED = "cloud_and_local_failed"
REASON_LOW_COMPLEXITY_ROUTED_LOCAL = "low_complexity_routed_local"
REASON_LOCAL_FAILED_FALLBACK_CLOUD = "local_failed_fallback_cloud"
REASON_LOCAL_AND_CLOUD_FAILED = "local_and_cloud_failed"
REASON_ESCALATED_LOW_CONFIDENCE = "escalated_low_confidence_to_cloud"
REASON_ESCALATION_FAILED_KEPT_LOCAL = "escalation_failed_kept_weak_local_answer"


def _redact_for_audit(segment: Segment) -> str:
    if not segment.is_sensitive:
        return segment.text
    entity_types = sorted({f.entity_type for f in segment.findings})
    return f"[REDACTED {len(segment.text)} chars: {', '.join(entity_types) or 'unknown'}]"


class HybridRouter:
    def __init__(
        self,
        *,
        detector: PiiDetector,
        local_client: LLMClient,
        cloud_client: LLMClient | None,
        circuit_breaker: CircuitBreaker,
        resource_guard: CloudResourceGuard,
        audit_trail: AuditTrail,
        sensitivity_threshold: float,
        local_circuit_breaker: CircuitBreaker | None = None,
        complexity_classifier: TaskComplexityClassifier | None = None,
        enable_complexity_routing: bool = False,
        enable_quality_escalation: bool = False,
        quality_escalation_mean_logprob_threshold: float = -1.0,
    ) -> None:
        self._detector = detector
        self._local_client = local_client
        self._cloud_client = cloud_client
        self._circuit_breaker = circuit_breaker
        self._resource_guard = resource_guard
        self._audit_trail = audit_trail
        self._sensitivity_threshold = sensitivity_threshold
        # Complexity-aware routing (scope expansion, off by default -- see
        # DECISIONS.md, "Complexity-aware routing"). When enabled, a
        # NON-sensitive segment the classifier calls "simple" is routed local
        # first instead of cloud first: the local model handles simple tasks
        # about as well as the cloud one, so there's no reason to spend cloud
        # quota/cost on them. This is purely a cost/efficiency optimization
        # layered on top of the sensitivity-based deny-by-default routing
        # above -- it never overrides a sensitivity decision, and defaults to
        # off so it can't change any already-validated default behavior.
        self._complexity_classifier = complexity_classifier
        self._enable_complexity_routing = enable_complexity_routing and complexity_classifier is not None
        # Quality-check-and-escalate cascade (scope expansion, off by
        # default -- see DECISIONS.md). ONLY ever consulted inside
        # _route_local_first, which is itself only reachable for segments
        # _route_segment already determined are non-sensitive (the
        # `force_local_reason is not None` branch returns before complexity/
        # quality logic is ever reached). This is a structural guarantee, not
        # a runtime check: there is no code path from a sensitivity-forced
        # local call into this escalation logic to accidentally trip.
        self._enable_quality_escalation = enable_quality_escalation
        self._quality_escalation_mean_logprob_threshold = quality_escalation_mean_logprob_threshold
        # Separate breaker for the LOCAL arm. Found via load testing: a dead/
        # unreachable local model means every request pays a full connection
        # attempt (which can be seconds, not milliseconds, depending on the
        # network stack -- see DECISIONS.md) before falling back. Without
        # this, N failed local attempts cost N times that penalty instead of
        # failing fast after the breaker trips. Defaults to a short
        # window/reset so it recovers quickly once the local model comes back.
        self._local_circuit_breaker = local_circuit_breaker or CircuitBreaker(
            failure_threshold=3, window_s=30.0, reset_timeout_s=15.0
        )

    @property
    def circuit_states(self) -> dict[str, str]:
        """Current breaker state for both arms -- exposed for observability
        (the /stats endpoint and dashboard), not used in routing logic itself.
        """
        return {
            "cloud": self._circuit_breaker.state.value,
            "local": self._local_circuit_breaker.state.value,
        }

    async def process(
        self, prompt: str, *, request_id: str | None = None
    ) -> list[RoutingDecision]:
        request_id = request_id or str(uuid.uuid4())

        # --- PRE-ROUTING HOOK: sensitivity detection ---
        try:
            # PiiDetector.analyze() is synchronous, CPU-bound spaCy/Presidio
            # inference. Calling it directly here would block the event loop
            # for the full inference duration on every request, serializing
            # all concurrent requests behind each other -- exactly the
            # collapse a load test at concurrency >1 would expose. Running it
            # in a thread keeps the loop free to serve other requests (and
            # spaCy's Cython inner loops release the GIL, so this is real
            # concurrency, not just non-blocking bookkeeping).
            findings = await asyncio.to_thread(self._detector.analyze, prompt)
            segments = segment_prompt(
                prompt, findings, sensitivity_threshold=self._sensitivity_threshold
            )
            detector_failed = False
        except DetectionError:
            # Fail closed: a broken detector must never be treated as "no PII
            # found". Treat the whole prompt as one sensitive segment instead.
            segments = (
                [Segment(text=prompt, start=0, end=len(prompt), is_sensitive=True, findings=[])]
                if prompt
                else []
            )
            detector_failed = True

        decisions: list[RoutingDecision] = []
        for index, segment in enumerate(segments):
            decisions.append(await self._route_segment(request_id, index, segment, detector_failed))
        return decisions

    async def _route_segment(
        self, request_id: str, index: int, segment: Segment, detector_failed: bool
    ) -> RoutingDecision:
        entity_types = sorted({f.entity_type for f in segment.findings})
        max_score = max((f.score for f in segment.findings), default=0.0)

        if not segment.text.strip():
            decision = RoutingDecision(
                request_id=request_id,
                segment_index=index,
                is_sensitive=segment.is_sensitive,
                max_pii_score=max_score,
                entity_types=entity_types,
                destination="blocked",
                reason=REASON_EMPTY_SEGMENT,
            )
            await self._audit(decision, segment)
            return decision

        # --- Hard-coded deny-by-default conditions: never send these to cloud ---
        force_local_reason: str | None = None
        if detector_failed:
            force_local_reason = REASON_DETECTOR_ERROR
        elif segment.is_sensitive:
            force_local_reason = REASON_PII_DETECTED
        elif self._cloud_client is None:
            force_local_reason = REASON_NO_CLOUD_CONFIGURED

        if force_local_reason is not None:
            response = await self._call_local(segment.text)
            if response is None:
                decision = RoutingDecision(
                    request_id=request_id,
                    segment_index=index,
                    is_sensitive=segment.is_sensitive,
                    max_pii_score=max_score,
                    entity_types=entity_types,
                    destination="blocked",
                    reason=f"{force_local_reason}+{REASON_LOCAL_UNAVAILABLE}",
                    error="local backend unavailable; refusing to fail open to cloud",
                )
            else:
                decision = RoutingDecision(
                    request_id=request_id,
                    segment_index=index,
                    is_sensitive=segment.is_sensitive,
                    max_pii_score=max_score,
                    entity_types=entity_types,
                    destination="local",
                    reason=force_local_reason,
                    response=response,
                )
            await self._audit(decision, segment)
            return decision

        # --- Low-sensitivity path: eligible for cloud, still guarded ---
        # Complexity-aware routing (opt-in): a "simple" non-sensitive segment
        # goes local-first instead of cloud-first, since the local model
        # handles it about as well and it costs nothing. This never applies
        # to a segment that reached this point any other way than "not
        # sensitive" -- it's a cost optimization layered after privacy, never
        # instead of it.
        if self._enable_complexity_routing:
            complexity = await asyncio.to_thread(self._complexity_classifier.predict, segment.text)  # type: ignore[union-attr]
            if complexity.label == "simple":
                decision = await self._route_local_first(request_id, index, segment, entity_types, max_score)
                await self._audit(decision, segment)
                return decision

        decision = await self._route_cloud_first(request_id, index, segment, entity_types, max_score)
        await self._audit(decision, segment)
        return decision

    async def _route_cloud_first(
        self, request_id: str, index: int, segment: Segment, entity_types: list[str], max_score: float
    ) -> RoutingDecision:
        cloud_response, cloud_error = await self._call_cloud_guarded(segment.text)
        circuit_state = self._circuit_breaker.state.value
        if cloud_response is not None:
            return RoutingDecision(
                request_id=request_id,
                segment_index=index,
                is_sensitive=False,
                max_pii_score=max_score,
                entity_types=entity_types,
                destination="cloud",
                reason=REASON_ROUTED_CLOUD,
                circuit_state=circuit_state,
                response=cloud_response,
            )

        # Cloud failed/unavailable/guardrail-tripped: degrade to local rather
        # than error out. Never retried within this call.
        local_response = await self._call_local(segment.text)
        if local_response is not None:
            return RoutingDecision(
                request_id=request_id,
                segment_index=index,
                is_sensitive=False,
                max_pii_score=max_score,
                entity_types=entity_types,
                destination="local",
                reason=f"{REASON_CLOUD_FAILED_FALLBACK_LOCAL}:{cloud_error}",
                circuit_state=circuit_state,
                response=local_response,
            )
        return RoutingDecision(
            request_id=request_id,
            segment_index=index,
            is_sensitive=False,
            max_pii_score=max_score,
            entity_types=entity_types,
            destination="blocked",
            reason=REASON_CLOUD_AND_LOCAL_FAILED,
            circuit_state=circuit_state,
            error=cloud_error,
        )

    async def _route_local_first(
        self, request_id: str, index: int, segment: Segment, entity_types: list[str], max_score: float
    ) -> RoutingDecision:
        local_response = await self._call_local(segment.text)
        if local_response is not None:
            if self._enable_quality_escalation:
                assessment = assess_quality(
                    local_response, mean_logprob_threshold=self._quality_escalation_mean_logprob_threshold
                )
                if not assessment.confident:
                    # The local answer came back but is weak by its own
                    # token-confidence signal. This segment was never
                    # privacy-restricted to begin with (complexity routing
                    # only ever sent it local first as a cost optimization),
                    # so trying cloud here is safe -- reuses the exact same
                    # cloud-escalation path as the "local failed outright"
                    # case below, just triggered by "weak" instead of "absent".
                    cloud_response, cloud_error = await self._call_cloud_guarded(segment.text)
                    circuit_state = self._circuit_breaker.state.value
                    if cloud_response is not None:
                        return RoutingDecision(
                            request_id=request_id,
                            segment_index=index,
                            is_sensitive=False,
                            max_pii_score=max_score,
                            entity_types=entity_types,
                            destination="cloud",
                            reason=f"{REASON_ESCALATED_LOW_CONFIDENCE}:{assessment.reason}",
                            circuit_state=circuit_state,
                            response=cloud_response,
                            mean_logprob=assessment.mean_logprob,
                        )
                    # Cloud escalation itself failed/unavailable -- don't
                    # throw away a real (if weak) local answer just because
                    # the upgrade attempt didn't pan out; still non-sensitive,
                    # still better than a blocked segment.
                    return RoutingDecision(
                        request_id=request_id,
                        segment_index=index,
                        is_sensitive=False,
                        max_pii_score=max_score,
                        entity_types=entity_types,
                        destination="local",
                        reason=f"{REASON_ESCALATION_FAILED_KEPT_LOCAL}:{assessment.reason}:{cloud_error}",
                        circuit_state=circuit_state,
                        response=local_response,
                        mean_logprob=assessment.mean_logprob,
                    )
            return RoutingDecision(
                request_id=request_id,
                segment_index=index,
                is_sensitive=False,
                max_pii_score=max_score,
                entity_types=entity_types,
                destination="local",
                reason=REASON_LOW_COMPLEXITY_ROUTED_LOCAL,
                response=local_response,
                mean_logprob=local_response.mean_logprob,
            )

        # Local failed: unlike the sensitive path, there's no privacy reason
        # to block here -- this segment was never going to be kept off cloud,
        # complexity routing just tried local first to save cost. Falling
        # back to cloud is safe and correct.
        cloud_response, cloud_error = await self._call_cloud_guarded(segment.text)
        circuit_state = self._circuit_breaker.state.value
        if cloud_response is not None:
            return RoutingDecision(
                request_id=request_id,
                segment_index=index,
                is_sensitive=False,
                max_pii_score=max_score,
                entity_types=entity_types,
                destination="cloud",
                reason=REASON_LOCAL_FAILED_FALLBACK_CLOUD,
                circuit_state=circuit_state,
                response=cloud_response,
            )
        return RoutingDecision(
            request_id=request_id,
            segment_index=index,
            is_sensitive=False,
            max_pii_score=max_score,
            entity_types=entity_types,
            destination="blocked",
            reason=f"{REASON_LOCAL_AND_CLOUD_FAILED}:{cloud_error}",
            circuit_state=circuit_state,
            error=cloud_error,
        )

    async def _call_local(self, text: str) -> LLMResponse | None:
        try:
            async with self._local_circuit_breaker.guard():
                return await self._local_client.generate(text)
        except CircuitOpenError:
            return None
        except ModelUnavailableError:
            return None

    async def _call_cloud_guarded(self, text: str) -> tuple[LLMResponse | None, str | None]:
        if self._cloud_client is None:
            return None, "cloud_arm_not_configured"
        try:
            async with self._circuit_breaker.guard():
                async with self._resource_guard.guard():
                    response = await self._cloud_client.generate(text)
                    return response, None
        except CircuitOpenError as exc:
            return None, f"circuit_open:{exc}"
        except ResourceExhaustedError as exc:
            return None, f"resource_exhausted:{exc}"
        except ModelUnavailableError as exc:
            return None, f"model_unavailable:{exc}"

    async def _audit(self, decision: RoutingDecision, segment: Segment) -> None:
        # --- POST-ROUTING HOOK: record exactly what was decided and what was
        # actually sent (redacted), independent of whether the call succeeded ---
        response = decision.response
        await self._audit_trail.record(
            AuditRecord(
                request_id=decision.request_id,
                segment_index=decision.segment_index,
                entity_types=decision.entity_types,
                max_pii_score=decision.max_pii_score,
                destination=decision.destination,
                reason=decision.reason,
                redacted_text=_redact_for_audit(segment),
                backend=response.backend if response else None,
                model=response.model if response else None,
                latency_ms=response.latency_ms if response else None,
                estimated_cost_usd=response.estimated_cost_usd if response else None,
                circuit_state=decision.circuit_state,
                error=decision.error,
                mean_logprob=decision.mean_logprob,
            )
        )
