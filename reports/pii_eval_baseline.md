# PII Detector — Baseline Evaluation (first real run)

**Run date:** 2026-07-29
**Command:** `.venv/Scripts/python.exe scripts/run_pii_eval.py`
**Detector:** `PiiDetector` (Presidio `AnalyzerEngine` + spaCy `en_core_web_lg`), curated entity
list from `config.DEFAULT_PII_ENTITIES`
**Dataset:** `eval.build_default_dataset()`, 48 labeled examples (see DECISIONS.md for category
breakdown), score threshold = 0.4 (`settings.pii_route_local_threshold`)

This is a genuine measured run, not an estimate — see PROGRESS.md, the first time any of this
codebase actually executed. Two real bugs were found and fixed in the process (see DECISIONS.md,
"First real test run").

## Results

```
Dataset: 48 examples, 0 detector errors

--- Span-level per-entity-type F1 ---
      CREDIT_CARD: P=1.000 R=1.000 F1=1.000  (tp=4 fp=0 fn=0)
    EMAIL_ADDRESS: P=1.000 R=0.833 F1=0.909  (tp=5 fp=0 fn=1)
        IBAN_CODE: P=1.000 R=1.000 F1=1.000  (tp=1 fp=0 fn=0)
       IP_ADDRESS: P=1.000 R=1.000 F1=1.000  (tp=1 fp=0 fn=0)
         LOCATION: P=0.500 R=0.750 F1=0.600  (tp=3 fp=3 fn=1)
           PERSON: P=0.875 R=0.875 F1=0.875  (tp=7 fp=1 fn=1)
     PHONE_NUMBER: P=1.000 R=1.000 F1=1.000  (tp=5 fp=0 fn=0)
      US_PASSPORT: P=1.000 R=1.000 F1=1.000  (tp=1 fp=0 fn=0)
           US_SSN: P=1.000 R=0.833 F1=0.909  (tp=5 fp=0 fn=1)
         MACRO F1: 0.921

--- Segment-level binary sensitivity F1 (what routing depends on) ---
  Precision: 0.935
  Recall:    0.935
  F1:        0.935
```

**Resume claim was ~0.89 macro F1 (floor, not ceiling). Measured: 0.921.** Exceeds it — genuinely,
on our own curated dataset, not by adjusting the target to fit the result.

## The one real weakness found: LOCATION over-flagging

`LOCATION` precision is 0.5 (3 false positives out of 6 predicted). Root cause, confirmed by
inspecting the actual mismatches: Presidio's spaCy-backed LOCATION recognizer fires on *any*
geographic mention — "Seattle" in "what's the weather usually like in Seattle" and "the United
States" in a general-knowledge question about how a bill becomes law both got flagged at 0.85
confidence, identically to a genuine street address tied to a person
("742 Evergreen Terrace, Springfield"). The recognizer doesn't distinguish "this is somebody's
address" from "this is a place mentioned in conversation."

**Why this isn't a security bug:** over-flagging LOCATION only pushes *more* traffic to the local
arm than strictly necessary — the failure direction is "too conservative," never "leaked
something sensitive." It's a cost/efficiency issue (unnecessary local routing), not a privacy one.

**Logged as a scope-expansion candidate, not fixed yet** (see DECISIONS.md): a cheap follow-up
would gate LOCATION escalation on a street-address-shaped pattern (digit + street-suffix word) or
proximity to a PERSON entity, rather than trusting the raw NER tag alone. Deferred in favor of
finishing the load-testing and cost-tracking phases first; revisit if there's time before final
polish.

## One data-quality bug this run caught in the dataset itself

The original dataset used `123-45-6789`, `987-65-4320`, and `123456789` as example SSNs — all
three are on Presidio's `UsSsnRecognizer.invalidate_result()` blacklist of well-known textbook/
placeholder SSNs (it explicitly excludes `123456789`, `987654320`, `078051120` regardless of
formatting). All three examples silently produced zero findings until this was traced down.
Replaced with non-blacklisted numbers (`234-56-7890`, `512-34-9876`, `345678901`). This is exactly
the kind of thing that only surfaces by actually running the code against the real library.
