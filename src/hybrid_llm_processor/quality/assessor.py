"""Confidence scoring for a completed local-model response, used by the
router's quality-escalation cascade (see DECISIONS.md, "Quality-check-and-
escalate cascade") to decide whether a "successful" local answer was actually
weak enough to be worth spending a cloud call to improve.

Deliberately NOT a second LLM call (an LLM judging another LLM's answer would
double the latency/cost this feature exists to avoid) and NOT keyword
matching alone (too easy to evade with rephrasing, and tells you nothing
about answers that are confidently wrong rather than hedging). Instead this
uses the model's own token-level log-probabilities -- a real, free-by-product
signal already returned in the same call (confirmed empirically against a
live Ollama server; see OllamaClient). A low mean log-probability means the
model itself found its own tokens surprising/unlikely, which correlates with
genuinely uncertain or low-quality output.

Three independent signals, checked in order (first match wins):
1. `done_reason == "length"` -- the model was truncated mid-answer by the
   token limit, not because it finished. An incomplete answer is weak
   regardless of how confident the truncated portion sounded.
2. A hedge/refusal phrase appears in the text -- a cheap backstop for the
   case where a model is verbally uncertain but was still individually
   confident about each (correctly predicted, common) hedging word.
3. Mean log-probability below a threshold -- the primary signal.

If none of the above are available (no logprobs, e.g. a non-Ollama backend,
or a model/Ollama version that doesn't return them) the assessor has no basis
to second-guess the response, so it defaults to trusting it (`confident`)
rather than escalating everything by default -- a missing signal is not
evidence of a weak answer.
"""

from __future__ import annotations

from dataclasses import dataclass

from hybrid_llm_processor.llm_clients import LLMResponse

DEFAULT_MEAN_LOGPROB_THRESHOLD = -1.0

# Deliberately short, high-precision list: phrases a model uses when hedging
# or refusing, not any word that might appear in a legitimately confident
# answer. Checked as case-insensitive substrings.
HEDGE_PHRASES: tuple[str, ...] = (
    "i'm not sure",
    "i am not sure",
    "i don't know",
    "i do not know",
    "as an ai",
    "i cannot help",
    "i can't help",
    "unable to help",
    "i apologize, but",
    "i'm sorry, but i",
    "i don't have enough information",
    "i do not have enough information",
    "it's unclear",
    "it is unclear",
    "i'm unable to",
    "i am unable to",
)


@dataclass(frozen=True)
class QualityAssessment:
    confident: bool
    reason: str
    mean_logprob: float | None = None


def assess_quality(
    response: LLMResponse, *, mean_logprob_threshold: float = DEFAULT_MEAN_LOGPROB_THRESHOLD
) -> QualityAssessment:
    if response.done_reason == "length":
        return QualityAssessment(
            confident=False, reason="truncated_by_max_tokens", mean_logprob=response.mean_logprob
        )

    lowered = response.text.lower()
    for phrase in HEDGE_PHRASES:
        if phrase in lowered:
            return QualityAssessment(
                confident=False, reason=f"hedge_phrase:{phrase}", mean_logprob=response.mean_logprob
            )

    if response.mean_logprob is not None and response.mean_logprob < mean_logprob_threshold:
        return QualityAssessment(
            confident=False, reason="low_token_confidence", mean_logprob=response.mean_logprob
        )

    return QualityAssessment(confident=True, reason="confident", mean_logprob=response.mean_logprob)
