"""Unit tests for the quality-escalation confidence scorer.

Each test builds a minimal LLMResponse to isolate exactly one of the three
signals (truncation, hedge phrase, low logprob) so a failure points straight
at which signal broke, not "assess_quality is wrong" in general.
"""

from __future__ import annotations

from hybrid_llm_processor.llm_clients import LLMResponse
from hybrid_llm_processor.quality import assess_quality
from hybrid_llm_processor.quality.assessor import DEFAULT_MEAN_LOGPROB_THRESHOLD


def _response(
    text: str = "Paris is the capital of France.",
    *,
    mean_logprob: float | None = -0.05,
    done_reason: str | None = "stop",
) -> LLMResponse:
    return LLMResponse(
        text=text,
        model="qwen3:14b",
        backend="local",
        latency_ms=100.0,
        prompt_tokens=5,
        completion_tokens=8,
        mean_logprob=mean_logprob,
        done_reason=done_reason,
    )


def test_confident_high_logprob_stop_reason() -> None:
    result = assess_quality(_response(mean_logprob=-0.02, done_reason="stop"))
    assert result.confident is True
    assert result.reason == "confident"


def test_low_logprob_below_threshold_is_not_confident() -> None:
    result = assess_quality(_response(mean_logprob=-2.5, done_reason="stop"))
    assert result.confident is False
    assert result.reason == "low_token_confidence"


def test_logprob_exactly_at_threshold_is_confident_not_below() -> None:
    result = assess_quality(_response(mean_logprob=DEFAULT_MEAN_LOGPROB_THRESHOLD, done_reason="stop"))
    assert result.confident is True


def test_logprob_just_below_threshold_is_not_confident() -> None:
    result = assess_quality(
        _response(mean_logprob=DEFAULT_MEAN_LOGPROB_THRESHOLD - 0.001, done_reason="stop")
    )
    assert result.confident is False


def test_truncated_by_max_tokens_is_not_confident_even_with_high_logprob() -> None:
    result = assess_quality(_response(mean_logprob=-0.01, done_reason="length"))
    assert result.confident is False
    assert result.reason == "truncated_by_max_tokens"


def test_hedge_phrase_is_not_confident_even_with_high_logprob() -> None:
    result = assess_quality(
        _response(text="I'm not sure, but maybe it's 42.", mean_logprob=-0.01, done_reason="stop")
    )
    assert result.confident is False
    assert result.reason.startswith("hedge_phrase:")


def test_hedge_phrase_check_is_case_insensitive() -> None:
    result = assess_quality(
        _response(text="I AM NOT SURE about this one.", mean_logprob=-0.01, done_reason="stop")
    )
    assert result.confident is False


def test_missing_logprob_defaults_to_confident_not_escalated() -> None:
    # No signal available (e.g. non-Ollama backend) must not be treated as
    # evidence of a weak answer -- escalating everything by default would
    # defeat the point of a *targeted* cascade.
    result = assess_quality(_response(mean_logprob=None, done_reason="stop"))
    assert result.confident is True
    assert result.mean_logprob is None


def test_missing_done_reason_does_not_crash_and_falls_through_to_logprob_check() -> None:
    result = assess_quality(_response(mean_logprob=-0.01, done_reason=None))
    assert result.confident is True


def test_custom_threshold_is_respected() -> None:
    response = _response(mean_logprob=-0.5, done_reason="stop")
    assert assess_quality(response, mean_logprob_threshold=-1.0).confident is True
    assert assess_quality(response, mean_logprob_threshold=-0.1).confident is False


def test_assessment_carries_mean_logprob_through_for_audit_visibility() -> None:
    result = assess_quality(_response(mean_logprob=-3.7, done_reason="stop"))
    assert result.mean_logprob == -3.7
