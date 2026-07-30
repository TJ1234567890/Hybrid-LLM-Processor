"""Prompt parser: splits a prompt into alternating sensitive/non-sensitive spans
from Presidio's char-offset findings, rather than pre-splitting into sentences.

Working directly from PII char offsets (then merging overlapping/adjacent spans)
is more precise than sentence-splitting first: it isolates exactly the sensitive
substring plus a configurable context margin, leaving the rest of the sentence
free to go to the cloud arm. This mirrors how Presidio's own anonymizer treats
spans, and keeps the routing granularity independent of sentence-boundary
heuristics (which would need their own NLP pass to get right).
"""

from __future__ import annotations

from pydantic import BaseModel

from hybrid_llm_processor.detector import PiiFinding


class Segment(BaseModel):
    text: str
    start: int
    end: int
    is_sensitive: bool
    findings: list[PiiFinding] = []


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def segment_prompt(
    text: str,
    findings: list[PiiFinding],
    *,
    sensitivity_threshold: float,
    context_margin: int = 0,
) -> list[Segment]:
    if not text:
        return []

    sensitive_findings = [f for f in findings if f.score >= sensitivity_threshold]
    if not sensitive_findings:
        return [Segment(text=text, start=0, end=len(text), is_sensitive=False, findings=[])]

    raw_intervals = [
        (max(0, f.start - context_margin), min(len(text), f.end + context_margin))
        for f in sensitive_findings
    ]
    merged = _merge_intervals(raw_intervals)

    segments: list[Segment] = []
    cursor = 0
    for start, end in merged:
        if start > cursor:
            gap = text[cursor:start]
            if gap:
                segments.append(
                    Segment(text=gap, start=cursor, end=start, is_sensitive=False, findings=[])
                )
        overlapping = [f for f in sensitive_findings if f.start < end and f.end > start]
        segments.append(
            Segment(text=text[start:end], start=start, end=end, is_sensitive=True, findings=overlapping)
        )
        cursor = end
    if cursor < len(text):
        tail = text[cursor:]
        if tail:
            segments.append(
                Segment(text=tail, start=cursor, end=len(text), is_sensitive=False, findings=[])
            )
    return segments
