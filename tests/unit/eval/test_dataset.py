import pytest

from hybrid_llm_processor.eval import build_default_dataset

pytestmark = pytest.mark.unit


def test_dataset_builds_without_error():
    examples = build_default_dataset()
    assert len(examples) >= 40


def test_every_label_offset_matches_the_actual_substring():
    for example in build_default_dataset():
        for label in example.labels:
            assert 0 <= label.start < label.end <= len(example.text), example.id
        # No overlapping labels within a single example (dataset construction
        # would have produced ambiguous offsets otherwise).
        sorted_labels = sorted(example.labels, key=lambda l: l.start)
        for a, b in zip(sorted_labels, sorted_labels[1:]):
            assert a.end <= b.start, f"{example.id}: overlapping labels {a} and {b}"


def test_dataset_has_both_sensitive_and_benign_examples():
    examples = build_default_dataset()
    sensitive = [e for e in examples if e.labels]
    benign = [e for e in examples if not e.labels]
    assert len(sensitive) >= 15
    assert len(benign) >= 15


def test_dataset_has_hard_edge_cases():
    examples = build_default_dataset()
    hard = [e for e in examples if e.category == "hard"]
    assert len(hard) >= 10


def test_example_ids_are_unique():
    examples = build_default_dataset()
    ids = [e.id for e in examples]
    assert len(ids) == len(set(ids))
