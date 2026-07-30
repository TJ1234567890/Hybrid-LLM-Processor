"""Runs the real Presidio-based PiiDetector against the labeled dataset and
prints both F1 metrics (span-level per-entity macro-F1, segment-level binary
sensitivity F1). This is the actual measurement referenced in DECISIONS.md and
the eval report -- run it, don't estimate it.

Usage: .venv/Scripts/python.exe scripts/run_pii_eval.py
"""

from __future__ import annotations

from hybrid_llm_processor.config import settings
from hybrid_llm_processor.detector import PiiDetector
from hybrid_llm_processor.eval import build_default_dataset, evaluate


def main() -> None:
    dataset = build_default_dataset()
    detector = PiiDetector(entities=settings.pii_entities)
    result = evaluate(detector, dataset, score_threshold=settings.pii_route_local_threshold)

    print(f"Dataset: {result.n_examples} examples, {result.detector_errors} detector errors")
    print(f"Score threshold: {settings.pii_route_local_threshold}")
    print()
    print("--- Span-level per-entity-type F1 ---")
    for entity_type, stats in sorted(result.per_entity.items()):
        print(
            f"  {entity_type:>15}: P={stats.precision:.3f} R={stats.recall:.3f} "
            f"F1={stats.f1:.3f}  (tp={stats.true_positives} fp={stats.false_positives} "
            f"fn={stats.false_negatives})"
        )
    print(f"  {'MACRO F1':>15}: {result.macro_f1:.3f}")
    print()
    print("--- Segment-level binary sensitivity F1 (what routing depends on) ---")
    print(f"  Precision: {result.sensitivity_precision:.3f}")
    print(f"  Recall:    {result.sensitivity_recall:.3f}")
    print(f"  F1:        {result.sensitivity_f1:.3f}")


if __name__ == "__main__":
    main()
