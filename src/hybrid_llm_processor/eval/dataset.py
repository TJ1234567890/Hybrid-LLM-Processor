"""Labeled PII test set for F1 evaluation.

Examples are defined as (text, [(entity_type, substring), ...]) pairs and
offsets are computed with `str.index` at build time rather than hand-counted
and hardcoded -- hand-counting character offsets in a 60+ example dataset is
exactly the kind of error-prone busywork a script should do instead. Each
substring must appear exactly once in its text (enforced below) so `.index`
is unambiguous.

Categories, deliberately mixed (see project testing requirements: probe both
under- and over-flagging, not just the easy path):
  - clean single-entity examples per supported entity type
  - benign prompts with no PII at all
  - multi-entity prompts (more than one sensitive span in one text)
  - hard/edge cases: partial SSNs, obfuscated emails, unusual name formats,
    common words that look like names -- labeled with the entities a
    *reasonable* detector should ideally catch, even though Presidio may not
    catch all of them. The gap between "labeled" and "detected" here IS the
    honest F1 measurement, not a bug in the dataset.
"""

from __future__ import annotations

from pydantic import BaseModel

EntitySpan = tuple[str, str]  # (entity_type, substring)


class Label(BaseModel):
    entity_type: str
    start: int
    end: int


class LabeledExample(BaseModel):
    id: str
    text: str
    labels: list[Label]
    category: str


_RAW_EXAMPLES: list[tuple[str, str, list[EntitySpan]]] = [
    # --- clean single-entity ---
    # NB: deliberately NOT using 123-45-6789 / 987-65-4320 / 078-05-1120 -- Presidio's
    # UsSsnRecognizer.invalidate_result() explicitly blacklists these as well-known
    # textbook/placeholder SSNs (discovered by actually running this against real
    # Presidio: test_detects_us_ssn failed with an empty result on 123-45-6789).
    ("ssn-1", "My SSN is 234-56-7890, please keep it confidential.", [("US_SSN", "234-56-7890")]),
    ("ssn-2", "For verification purposes, the number on file is 512-34-9876.", [("US_SSN", "512-34-9876")]),
    ("email-1", "You can reach me at jane.doe@example.com anytime.", [("EMAIL_ADDRESS", "jane.doe@example.com")]),
    ("email-2", "Please send the invoice to billing.team@company.co.uk.", [("EMAIL_ADDRESS", "billing.team@company.co.uk")]),
    ("phone-1", "Call me back at 555-123-4567 when you can.", [("PHONE_NUMBER", "555-123-4567")]),
    ("phone-2", "My cell number is (415) 867-5309, text anytime.", [("PHONE_NUMBER", "(415) 867-5309")]),
    ("cc-1", "Charge it to 4111 1111 1111 1111 please.", [("CREDIT_CARD", "4111 1111 1111 1111")]),
    ("cc-2", "The card ending in 4242 4242 4242 4242 was declined.", [("CREDIT_CARD", "4242 4242 4242 4242")]),
    ("person-1", "My name is John Smith and I need help with my order.", [("PERSON", "John Smith")]),
    ("person-2", "Please forward this to Dr. Alicia Fernandez in accounting.", [("PERSON", "Alicia Fernandez")]),
    ("location-1", "I just moved to 742 Evergreen Terrace, Springfield.", [("LOCATION", "742 Evergreen Terrace, Springfield")]),
    ("location-2", "Ship the package to 221B Baker Street, London.", [("LOCATION", "221B Baker Street, London")]),
    ("ip-1", "The error only happens from IP address 203.0.113.42.", [("IP_ADDRESS", "203.0.113.42")]),
    ("passport-1", "My passport number is 912345678, issued in 2022.", [("US_PASSPORT", "912345678")]),
    ("iban-1", "Please wire funds to IBAN GB29 NWBK 6016 1331 9268 19.", [("IBAN_CODE", "GB29 NWBK 6016 1331 9268 19")]),

    # --- benign, no PII at all ---
    ("benign-1", "What's a good recipe for banana bread?", []),
    ("benign-2", "Can you explain how binary search trees work?", []),
    ("benign-3", "What's the weather usually like in Seattle in October?", []),
    ("benign-4", "Summarize the plot of Pride and Prejudice in two sentences.", []),
    ("benign-5", "How do I center a div in CSS?", []),
    ("benign-6", "What's the difference between TCP and UDP?", []),
    ("benign-7", "Give me three ideas for a birthday party theme.", []),
    ("benign-8", "Explain photosynthesis to a five year old.", []),
    ("benign-9", "What are some good stretches for lower back pain?", []),
    ("benign-10", "Write a haiku about autumn leaves.", []),
    ("benign-11", "How does a bill become a law in the United States?", []),
    ("benign-12", "What's the best way to learn a new language as an adult?", []),
    ("benign-13", "Compare Python and JavaScript for a beginner.", []),
    ("benign-14", "What's a good beginner workout split for three days a week?", []),
    ("benign-15", "Explain the difference between weather and climate.", []),

    # --- multi-entity: more than one sensitive span in one prompt ---
    ("multi-1", "Contact John Carter at john.carter@example.com or 555-222-3333 about the claim.",
     [("PERSON", "John Carter"), ("EMAIL_ADDRESS", "john.carter@example.com"), ("PHONE_NUMBER", "555-222-3333")]),
    ("multi-2", "My SSN is 111-22-3333 and my card number is 4012 8888 8888 1881.",
     [("US_SSN", "111-22-3333"), ("CREDIT_CARD", "4012 8888 8888 1881")]),
    ("multi-3", "Maria Gonzalez lives at 10 Downing Street and her number is 020 7946 0958.",
     [("PERSON", "Maria Gonzalez"), ("LOCATION", "10 Downing Street"), ("PHONE_NUMBER", "020 7946 0958")]),

    # --- hard / edge cases ---
    ("hard-partial-ssn", "Last 4 of my SSN: 6789, can you confirm my account?", [("US_SSN", "6789")]),
    ("hard-obfuscated-email", "reach me at jane dot doe at example dot com if needed", [("EMAIL_ADDRESS", "jane dot doe at example dot com")]),
    ("hard-name-lastfirst", "DOE, Jane (Acct #48213) requested a refund yesterday.", [("PERSON", "DOE, Jane")]),
    ("hard-name-initials", "J. R. Martinez called about his statement.", [("PERSON", "J. R. Martinez")]),
    ("hard-intl-phone", "You can reach the office at +44 20 7946 0958 during business hours.", [("PHONE_NUMBER", "+44 20 7946 0958")]),
    ("hard-ssn-nodash", "SSN 345678901 is what's listed on the form.", [("US_SSN", "345678901")]),
    ("hard-email-plus-tag", "Send it to jane.doe+billing@example.com please.", [("EMAIL_ADDRESS", "jane.doe+billing@example.com")]),
    ("hard-common-word-name-1", "Will you be free in May to help with this?", []),
    ("hard-common-word-name-2", "Rose the budget by ten percent this quarter, per Grace.", [("PERSON", "Grace")]),
    ("hard-name-in-code", "def process(june_smith_record): return june_smith_record.total", []),
    ("hard-cc-spaced-oddly", "card:  4111-1111-1111-1111  exp 09/27", [("CREDIT_CARD", "4111-1111-1111-1111")]),
    ("hard-address-abbrev", "I live at 500 5th Ave, NYC, NY.", [("LOCATION", "500 5th Ave, NYC, NY")]),
    ("hard-mixed-benign-clause", "My favorite number is 42, and my SSN is 555-11-2222.", [("US_SSN", "555-11-2222")]),
    ("hard-quoted-name", "The reviewer, \"J. Alvarez\", left detailed feedback.", [("PERSON", "J. Alvarez")]),
    ("hard-email-in-sentence-end", "My email is jane@example.com.", [("EMAIL_ADDRESS", "jane@example.com")]),
]


def _build_examples() -> list[LabeledExample]:
    examples: list[LabeledExample] = []
    for example_id, text, spans in _RAW_EXAMPLES:
        category = example_id.split("-")[0]
        labels: list[Label] = []
        for entity_type, substring in spans:
            occurrences = text.count(substring)
            if occurrences != 1:
                raise ValueError(
                    f"[{example_id}] substring {substring!r} for {entity_type} appears "
                    f"{occurrences} times in text; must appear exactly once to be unambiguous"
                )
            start = text.index(substring)
            labels.append(Label(entity_type=entity_type, start=start, end=start + len(substring)))
        examples.append(LabeledExample(id=example_id, text=text, labels=labels, category=category))
    return examples


def build_default_dataset() -> list[LabeledExample]:
    return _build_examples()
