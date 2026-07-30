import pytest

from hybrid_llm_processor.detector import DetectionError, PiiFinding
from hybrid_llm_processor.eval import LabeledExample, Label, evaluate

pytestmark = pytest.mark.unit


class ScriptedDetector:
    """Test double: returns pre-scripted findings per exact text, or raises a
    pre-scripted exception. Duck-types PiiDetector.analyze() without needing
    Presidio/spaCy installed.
    """

    def __init__(self, responses: dict[str, object]) -> None:
        self._responses = responses

    def analyze(self, text: str, *, language: str = "en") -> list[PiiFinding]:
        response = self._responses.get(text, [])
        if isinstance(response, Exception):
            raise response
        return response  # type: ignore[return-value]


def _example(id_: str, text: str, labels: list[tuple[str, int, int]]) -> LabeledExample:
    return LabeledExample(
        id=id_,
        text=text,
        category="test",
        labels=[Label(entity_type=et, start=s, end=e) for et, s, e in labels],
    )


def test_perfect_detector_yields_f1_of_one():
    text = "call 555-123-4567"
    examples = [_example("a", text, [("PHONE_NUMBER", 5, 17)])]
    finding = PiiFinding(entity_type="PHONE_NUMBER", start=5, end=17, score=0.9, text="555-123-4567")
    detector = ScriptedDetector({text: [finding]})

    result = evaluate(detector, examples, score_threshold=0.4)

    assert result.macro_f1 == pytest.approx(1.0)
    assert result.sensitivity_f1 == pytest.approx(1.0)
    assert result.detector_errors == 0


def test_missed_entity_counts_as_false_negative():
    text = "call 555-123-4567"
    examples = [_example("a", text, [("PHONE_NUMBER", 5, 17)])]
    detector = ScriptedDetector({text: []})

    result = evaluate(detector, examples, score_threshold=0.4)

    assert result.per_entity["PHONE_NUMBER"].false_negatives == 1
    assert result.macro_f1 == pytest.approx(0.0)
    assert result.sensitivity_recall == pytest.approx(0.0)


def test_spurious_finding_on_benign_text_counts_as_false_positive():
    text = "what's the weather like"
    examples = [_example("a", text, [])]
    finding = PiiFinding(entity_type="PERSON", start=0, end=5, score=0.6, text="what's")
    detector = ScriptedDetector({text: [finding]})

    result = evaluate(detector, examples, score_threshold=0.4)

    assert result.per_entity["PERSON"].false_positives == 1
    assert result.sensitivity_precision == pytest.approx(0.0)


def test_findings_below_score_threshold_are_ignored():
    text = "my ssn is 123-45-6789"
    examples = [_example("a", text, [("US_SSN", 10, 21)])]
    low_confidence = PiiFinding(entity_type="US_SSN", start=10, end=21, score=0.1, text="123-45-6789")
    detector = ScriptedDetector({text: [low_confidence]})

    result = evaluate(detector, examples, score_threshold=0.4)

    assert result.per_entity["US_SSN"].true_positives == 0
    assert result.per_entity["US_SSN"].false_negatives == 1


def test_detector_error_is_fail_closed_and_counted_separately():
    text = "benign text"
    examples = [_example("a", text, [])]
    detector = ScriptedDetector({text: DetectionError("boom")})

    result = evaluate(detector, examples, score_threshold=0.4)

    assert result.detector_errors == 1
    # Fail-closed against a non-sensitive ground truth == a sensitivity false positive.
    assert result.sensitivity_precision == pytest.approx(0.0)


def test_macro_f1_averages_across_entity_types_not_examples():
    email_text = "email a@b.com"
    ssn_text = "ssn 111-22-3333"
    examples = [
        _example("a", email_text, [("EMAIL_ADDRESS", 6, 13)]),
        _example("b", ssn_text, [("US_SSN", 4, 15)]),
    ]
    email_finding = PiiFinding(entity_type="EMAIL_ADDRESS", start=6, end=13, score=0.9, text="a@b.com")
    detector = ScriptedDetector({email_text: [email_finding], ssn_text: []})

    result = evaluate(detector, examples, score_threshold=0.4)

    # EMAIL_ADDRESS f1 = 1.0 (perfect), US_SSN f1 = 0.0 (missed entirely).
    # Macro-averaging across the 2 entity types, not the 2 examples, gives 0.5.
    assert result.macro_f1 == pytest.approx(0.5)


def test_overlapping_but_not_identical_span_still_counts_as_match():
    text = "contact jane doe today"
    examples = [_example("a", text, [("PERSON", 8, 17)])]  # "jane doe"
    # detector finds only "jane" (partial overlap) -- should still count as TP
    # under overlap-based matching, not exact-span matching.
    finding = PiiFinding(entity_type="PERSON", start=8, end=12, score=0.7, text="jane")
    detector = ScriptedDetector({text: [finding]})

    result = evaluate(detector, examples, score_threshold=0.4)

    assert result.per_entity["PERSON"].true_positives == 1
    assert result.per_entity["PERSON"].false_negatives == 0
