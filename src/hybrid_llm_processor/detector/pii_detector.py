"""Sensitivity detection: wraps Presidio's AnalyzerEngine (spaCy NER + regex/
checksum recognizers + context-aware scoring). We do not reinvent PII detection
here -- see DECISIONS.md for why Presidio was chosen and its measured limits.
"""

from __future__ import annotations

from pydantic import BaseModel

from hybrid_llm_processor.config import DEFAULT_PII_ENTITIES


class PiiFinding(BaseModel):
    entity_type: str
    start: int
    end: int
    score: float
    text: str


class DetectorInitError(Exception):
    """Raised if the underlying analyzer/NLP model fails to load (e.g. missing
    spaCy model). Fatal at startup -- there is no safe way to route without a
    working detector, so this should not be caught and papered over.
    """


class DetectionError(Exception):
    """Raised when analysis of a specific text fails at request time. Callers
    (the router) MUST treat this as 'assume sensitive, route local' -- never
    catch-and-return-empty, which would silently fail open toward leaking
    unclassified content to the cloud arm.
    """


def _build_analyzer(spacy_model: str):
    # Imported lazily: presidio_analyzer/spacy are heavy (load a full NLP
    # pipeline) and we don't want that cost paid by anything that merely
    # imports this module for its types (e.g. tests that only check wiring).
    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    provider = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": spacy_model}],
        }
    )
    nlp_engine = provider.create_engine()
    return AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])


class PiiDetector:
    def __init__(
        self,
        entities: list[str] | None = None,
        *,
        min_return_score: float = 0.0,
        spacy_model: str = "en_core_web_lg",
    ) -> None:
        self._entities = list(entities) if entities is not None else list(DEFAULT_PII_ENTITIES)
        self._min_return_score = min_return_score
        try:
            self._analyzer = _build_analyzer(spacy_model)
        except Exception as exc:  # noqa: BLE001 -- deliberately broad: any load
            # failure here is fatal and must not masquerade as "no PII found".
            raise DetectorInitError(
                f"Failed to initialize Presidio analyzer with spaCy model "
                f"'{spacy_model}': {exc}"
            ) from exc

    def analyze(self, text: str, *, language: str = "en") -> list[PiiFinding]:
        if not text.strip():
            return []
        try:
            results = self._analyzer.analyze(
                text=text,
                entities=self._entities,
                language=language,
                score_threshold=self._min_return_score,
            )
        except Exception as exc:  # noqa: BLE001 -- see DetectionError docstring
            raise DetectionError(f"PII analysis failed: {exc}") from exc

        return [
            PiiFinding(
                entity_type=r.entity_type,
                start=r.start,
                end=r.end,
                score=r.score,
                text=text[r.start : r.end],
            )
            for r in results
        ]

    @property
    def entities(self) -> list[str]:
        return list(self._entities)


def max_score(findings: list[PiiFinding]) -> float:
    return max((f.score for f in findings), default=0.0)


def is_sensitive(findings: list[PiiFinding], threshold: float) -> bool:
    return max_score(findings) >= threshold
