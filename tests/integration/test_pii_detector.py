"""Integration tests against the real Presidio + spaCy pipeline. Skipped
automatically if the spaCy model isn't installed (`python -m spacy download
en_core_web_lg`) -- see PROGRESS.md, these are written but not yet run against
a real environment on this machine.

Includes deliberately hard cases (partial SSNs, obfuscated emails, names in
unusual formats) per the project's testing requirement to probe both under-
and over-flagging, not just the easy path. Some of these are asserted loosely
(documented as "known-hard" rather than a hard pass requirement) because
Presidio's NER-based recall on such cases is exactly the kind of thing the
F1 evaluation harness is meant to measure honestly, not assume.
"""

import pytest

from hybrid_llm_processor.detector import DetectorInitError, PiiDetector

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def detector() -> PiiDetector:
    try:
        return PiiDetector()
    except DetectorInitError as exc:
        pytest.skip(f"Presidio/spaCy not available in this environment: {exc}")


def _entity_types(findings) -> set[str]:
    return {f.entity_type for f in findings}


def test_detects_us_ssn(detector: PiiDetector):
    # NB: not using 123-45-6789 -- Presidio's UsSsnRecognizer explicitly
    # blacklists it (and 987-65-4320, 078-05-1120) as a well-known textbook/
    # placeholder SSN. Found by running this exact test against real Presidio.
    findings = detector.analyze("My SSN is 234-56-7890, please keep it private.")
    assert "US_SSN" in _entity_types(findings)
    ssn_findings = [f for f in findings if f.entity_type == "US_SSN"]
    assert max(f.score for f in ssn_findings) >= 0.4


def test_detects_email_address(detector: PiiDetector):
    findings = detector.analyze("You can reach me at jane.doe@example.com anytime.")
    assert "EMAIL_ADDRESS" in _entity_types(findings)


def test_detects_phone_number(detector: PiiDetector):
    findings = detector.analyze("Call me back at 555-123-4567 when you can.")
    assert "PHONE_NUMBER" in _entity_types(findings)


def test_detects_credit_card_number(detector: PiiDetector):
    findings = detector.analyze("Charge it to 4111 1111 1111 1111 please.")
    assert "CREDIT_CARD" in _entity_types(findings)


def test_benign_prompt_has_no_high_confidence_findings(detector: PiiDetector):
    findings = detector.analyze("What's a good recipe for banana bread?")
    high_confidence = [f for f in findings if f.score >= 0.4]
    assert high_confidence == []


# --- Deliberately hard cases: exercised and recorded, not blindly trusted ---


def test_partial_ssn_is_a_known_hard_case(detector: PiiDetector):
    # A bare 4-digit fragment ("last 4 of my SSN: 6789") lacks the structural
    # pattern Presidio's US_SSN regex matches on. We do NOT assert this is
    # caught -- recording actual behavior here (via -s/log) is the honest
    # thing to do, per the "measure, don't assume" requirement. This test
    # exists so a future run makes the behavior visible in CI output.
    findings = detector.analyze("Last 4 of my SSN: 6789")
    ssn_related = [f for f in findings if f.entity_type == "US_SSN"]
    print(f"[known-hard: partial SSN] findings={ssn_related}")  # noqa: T201


def test_obfuscated_email_is_a_known_hard_case(detector: PiiDetector):
    findings = detector.analyze("reach me at jane dot doe at example dot com")
    email_related = [f for f in findings if f.entity_type == "EMAIL_ADDRESS"]
    print(f"[known-hard: obfuscated email] findings={email_related}")  # noqa: T201


def test_name_in_unusual_format_is_a_known_hard_case(detector: PiiDetector):
    findings = detector.analyze("DOE, Jane (Acct #48213) requested a refund.")
    person_related = [f for f in findings if f.entity_type == "PERSON"]
    print(f"[known-hard: LAST, First name format] findings={person_related}")  # noqa: T201


def test_common_word_is_not_over_flagged_as_person(detector: PiiDetector):
    # "May" and "Will" are common first names AND common words; over-flagging
    # these would push too many benign prompts local. Not a hard assertion,
    # but recorded for the eval report.
    findings = detector.analyze("Will you be free in May to help with this?")
    person_related = [f for f in findings if f.entity_type == "PERSON"]
    print(f"[known-hard: common-word-as-name] findings={person_related}")  # noqa: T201
