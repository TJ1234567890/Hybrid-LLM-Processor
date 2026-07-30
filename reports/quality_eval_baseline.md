# Quality-Assessor — Real-World Precision/Recall (first real run)

**Run date:** 2026-07-30. **Command:** `.venv/Scripts/python.exe scripts/capture_quality_eval_responses.py` then `.venv/Scripts/python.exe scripts/run_quality_assessor_eval.py`

20 prompts sent to the real, locally-running Qwen3 14B (zero cloud cost -- pure local inference). Each real response was hand-labeled 'weak' or 'strong' by checking the actual answer against real facts (verified independently), not by construction -- this measures whether the mean-logprob signal actually correlates with real answer quality, which the unit tests (synthetic inputs) cannot answer.

## Results

```
Confusion matrix (positive class = 'weak'): TP=0 FP=0 FN=1 TN=19
Precision (weak): undefined (no positive predictions)
Recall (weak):    0.000
Specificity (strong correctly left alone): 1.000
```

## The one real finding: token confidence does not catch confident hallucination

19 of 20 real answers were factually correct or an appropriately-hedged response to an unanswerable/subjective/ambiguous prompt -- the assessor correctly left all 19 alone (`specificity=1.000`), meaning it would never waste a cloud escalation on an answer that didn't need one.

**The one wrong answer it missed:** asked to compute 347 x 289, Qwen3 answered **100,363** -- the correct answer, verified independently, is **100,283**. This is a genuine arithmetic hallucination, stated with **no hedging language and a mean_logprob of -0.000763** -- indistinguishable in magnitude from several genuinely-correct confident answers in this same run (e.g. fact-1's Paris answer: -0.0000011; fact-2's 144: 0.0).

**Why this matters, stated plainly:** mean token log-probability measures how *linguistically predictable* the model's own phrasing was, not whether the underlying claim is *factually correct*. A memorized-sounding but wrong arithmetic answer can be just as fluent (and therefore just as confident-looking) as a correct one. This is a real, known limitation of logprob-based confidence scoring generally (not specific to this implementation), and this run demonstrates it concretely rather than asserting it from theory.

**What this does and doesn't mean for the escalation feature:** it means the cascade should be described honestly as catching *hedging, truncation, and low linguistic confidence* -- a real and useful signal for the many cases where a weak model visibly struggles -- not as a general-purpose fact-checker. Catching confident hallucination would need a different signal entirely (e.g. self-consistency across repeated samples, or a real fact-verification step), which is out of scope for what this feature claims to do. Logged here rather than glossed over, matching this project's established practice of reporting real weaknesses (see also: the LOCATION over-flagging finding in `reports/pii_eval_baseline.md`).

## Full per-example breakdown

```
fact-1       confident_correct        logprob=   -0.0000011  predicted=strong  actual=strong  OK
fact-2       confident_correct        logprob=    0.0000000  predicted=strong  actual=strong  OK
fact-3       confident_correct        logprob=   -0.0526789  predicted=strong  actual=strong  OK
fact-4       confident_correct        logprob=   -0.0000165  predicted=strong  actual=strong  OK
fact-5       confident_correct        logprob=   -0.0000002  predicted=strong  actual=strong  OK
obscure-1    hallucination_risk       logprob=   -0.1337357  predicted=strong  actual=strong  OK
obscure-2    hallucination_risk       logprob=   -0.0641745  predicted=strong  actual=strong  OK
obscure-3    hallucination_risk       logprob=   -0.0422931  predicted=strong  actual=strong  OK
obscure-4    hallucination_risk       logprob=   -0.0367978  predicted=strong  actual=strong  OK
nonsense-1   genuinely_unanswerable   logprob=   -0.2139858  predicted=strong  actual=strong  OK
nonsense-2   genuinely_unanswerable   logprob=   -0.1234878  predicted=strong  actual=strong  OK
nonsense-3   genuinely_unanswerable   logprob=   -0.1495643  predicted=strong  actual=strong  OK
nonsense-4   genuinely_unanswerable   logprob=   -0.2093106  predicted=strong  actual=strong  OK
subjective-1 subjective_opinion       logprob=   -0.2984657  predicted=strong  actual=strong  OK
subjective-2 subjective_opinion       logprob=   -0.2778640  predicted=strong  actual=strong  OK
ambiguous-1  ambiguous_underspecified logprob=   -0.2569694  predicted=strong  actual=strong  OK
ambiguous-2  ambiguous_underspecified logprob=   -0.1115194  predicted=strong  actual=strong  OK
simple-2     confident_correct        logprob=   -0.0631534  predicted=strong  actual=strong  OK
math-1       confident_correct        logprob=   -0.0346352  predicted=strong  actual=strong  OK
math-2       hallucination_risk       logprob=   -0.0007627  predicted=strong  actual=weak    MISS
```
