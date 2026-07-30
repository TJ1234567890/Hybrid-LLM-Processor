import pytest

from hybrid_llm_processor.detector import PiiFinding
from hybrid_llm_processor.router.segmenter import segment_prompt

pytestmark = pytest.mark.unit


def _finding(entity_type: str, start: int, end: int, score: float) -> PiiFinding:
    return PiiFinding(entity_type=entity_type, start=start, end=end, score=score, text="")


def test_empty_text_returns_no_segments():
    assert segment_prompt("", [], sensitivity_threshold=0.4) == []


def test_no_findings_returns_single_non_sensitive_segment():
    text = "What's a good recipe for banana bread?"
    segments = segment_prompt(text, [], sensitivity_threshold=0.4)
    assert len(segments) == 1
    assert segments[0].text == text
    assert segments[0].is_sensitive is False


def test_findings_below_threshold_are_ignored():
    text = "My name is Bob and I like hiking."
    findings = [_finding("PERSON", 11, 14, 0.2)]  # below threshold
    segments = segment_prompt(text, findings, sensitivity_threshold=0.4)
    assert len(segments) == 1
    assert segments[0].is_sensitive is False


def test_single_finding_in_middle_produces_three_segments():
    text = "My SSN is 123-45-6789 for the loan."
    findings = [_finding("US_SSN", 10, 21, 0.9)]
    segments = segment_prompt(text, findings, sensitivity_threshold=0.4)

    assert [s.is_sensitive for s in segments] == [False, True, False]
    assert segments[0].text == "My SSN is "
    assert segments[1].text == "123-45-6789"
    assert segments[2].text == " for the loan."
    # reconstructing the segments must losslessly reproduce the original text
    assert "".join(s.text for s in segments) == text


def test_finding_at_very_start_has_no_leading_gap():
    text = "123-45-6789 is my SSN."
    findings = [_finding("US_SSN", 0, 11, 0.9)]
    segments = segment_prompt(text, findings, sensitivity_threshold=0.4)
    assert segments[0].is_sensitive is True
    assert segments[0].text == "123-45-6789"


def test_finding_at_very_end_has_no_trailing_gap():
    text = "call me at 555-123-4567"
    findings = [_finding("PHONE_NUMBER", 11, 23, 0.85)]
    segments = segment_prompt(text, findings, sensitivity_threshold=0.4)
    assert segments[-1].is_sensitive is True
    assert segments[-1].text == "555-123-4567"


def test_whole_text_sensitive_produces_single_segment():
    text = "123-45-6789"
    findings = [_finding("US_SSN", 0, len(text), 0.95)]
    segments = segment_prompt(text, findings, sensitivity_threshold=0.4)
    assert len(segments) == 1
    assert segments[0].is_sensitive is True


def test_overlapping_findings_are_merged_into_one_segment():
    text = "Contact Jane Doe about the account."
    findings = [
        _finding("PERSON", 8, 12, 0.85),  # "Jane"
        _finding("PERSON", 8, 16, 0.6),  # "Jane Doe" (overlapping span)
    ]
    segments = segment_prompt(text, findings, sensitivity_threshold=0.4)
    sensitive = [s for s in segments if s.is_sensitive]
    assert len(sensitive) == 1
    assert sensitive[0].text == "Jane Doe"
    assert {f.entity_type for f in sensitive[0].findings} == {"PERSON"}


def test_adjacent_findings_merge_without_gap():
    text = "abcdef"
    findings = [_finding("X", 0, 3, 0.9), _finding("X", 3, 6, 0.9)]
    segments = segment_prompt(text, findings, sensitivity_threshold=0.4)
    assert len(segments) == 1
    assert segments[0].text == "abcdef"


def test_multiple_disjoint_findings_produce_alternating_segments():
    text = "Email a@b.com or call 555-000-1111 for info."
    findings = [
        _finding("EMAIL_ADDRESS", 6, 14, 0.9),
        _finding("PHONE_NUMBER", 23, 35, 0.85),
    ]
    segments = segment_prompt(text, findings, sensitivity_threshold=0.4)
    sensitivities = [s.is_sensitive for s in segments]
    assert sensitivities == [False, True, False, True, False]
    assert "".join(s.text for s in segments) == text
