"""F1 evaluation harness, reporting two distinct metrics -- conflating them
would overstate or understate what actually matters for a router:

1. Span-level per-entity-type F1, macro-averaged across entity types. This is
   the classic PII-detection metric (comparable to PIIBench-style reporting):
   did we find the right entity type at roughly the right location.
2. Segment-level binary "is this sensitive at all" F1. This is what the
   router actually depends on for its core promise -- a prompt can be routed
   correctly (sensitive vs not) even if the *entity type* is subtly wrong, and
   this metric is not equivalent to averaging metric 1.

Both are computed from the same pass over the labeled set so they're always
reported side by side, never in isolation.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from hybrid_llm_processor.detector import DetectionError, PiiDetector
from hybrid_llm_processor.eval.dataset import LabeledExample


@dataclass
class EntityTypeStats:
    entity_type: str
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0

    @property
    def precision(self) -> float:
        denom = self.true_positives + self.false_positives
        return self.true_positives / denom if denom else 0.0

    @property
    def recall(self) -> float:
        denom = self.true_positives + self.false_negatives
        return self.true_positives / denom if denom else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) else 0.0


@dataclass
class EvalResult:
    per_entity: dict[str, EntityTypeStats] = field(default_factory=dict)
    macro_f1: float = 0.0
    sensitivity_precision: float = 0.0
    sensitivity_recall: float = 0.0
    sensitivity_f1: float = 0.0
    detector_errors: int = 0
    n_examples: int = 0


def _spans_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _safe_div(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def evaluate(
    detector: PiiDetector,
    examples: list[LabeledExample],
    *,
    score_threshold: float,
) -> EvalResult:
    per_entity: dict[str, EntityTypeStats] = {}
    detector_errors = 0
    sens_tp = sens_fp = sens_fn = 0

    for example in examples:
        true_sensitive = len(example.labels) > 0
        try:
            findings = [f for f in detector.analyze(example.text) if f.score >= score_threshold]
        except DetectionError:
            # Mirrors the router's fail-closed contract: a detector error is
            # treated as "assume sensitive", not "no PII found". Excluded from
            # span-level scoring (there's nothing to match), counted separately.
            detector_errors += 1
            findings = []
            predicted_sensitive = True
        else:
            predicted_sensitive = len(findings) > 0

        if true_sensitive and predicted_sensitive:
            sens_tp += 1
        elif predicted_sensitive:
            sens_fp += 1
        elif true_sensitive:
            sens_fn += 1

        remaining_findings = list(findings)
        for label in example.labels:
            stats = per_entity.setdefault(label.entity_type, EntityTypeStats(label.entity_type))
            match = next(
                (
                    f
                    for f in remaining_findings
                    if f.entity_type == label.entity_type
                    and _spans_overlap(f.start, f.end, label.start, label.end)
                ),
                None,
            )
            if match is not None:
                stats.true_positives += 1
                remaining_findings.remove(match)
            else:
                stats.false_negatives += 1
        for finding in remaining_findings:
            stats = per_entity.setdefault(finding.entity_type, EntityTypeStats(finding.entity_type))
            stats.false_positives += 1

    macro_f1 = (
        sum(stats.f1 for stats in per_entity.values()) / len(per_entity) if per_entity else 0.0
    )
    sensitivity_precision = _safe_div(sens_tp, sens_tp + sens_fp)
    sensitivity_recall = _safe_div(sens_tp, sens_tp + sens_fn)
    sensitivity_f1 = _safe_div(
        2 * sensitivity_precision * sensitivity_recall, sensitivity_precision + sensitivity_recall
    )

    return EvalResult(
        per_entity=per_entity,
        macro_f1=macro_f1,
        sensitivity_precision=sensitivity_precision,
        sensitivity_recall=sensitivity_recall,
        sensitivity_f1=sensitivity_f1,
        detector_errors=detector_errors,
        n_examples=len(examples),
    )
