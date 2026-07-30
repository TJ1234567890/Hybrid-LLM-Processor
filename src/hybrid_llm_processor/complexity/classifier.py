"""Task-complexity classifier: TF-IDF + LogisticRegression choosing between
"simple" (the local model handles it about as well as a stronger one would)
and "complex" (benefits from a stronger model).

Chose TF-IDF + LogisticRegression over calling another LLM to classify
complexity for an obvious reason: it has to run inline on every non-sensitive
segment, in-process, in low single-digit milliseconds -- a linear model over
sparse n-gram features is the right tool for that, not a second network call.

Trained fresh at construction from the small curated seed dataset (~40
examples) -- training takes well under 100ms at this size, so persisting a
model file isn't worth the complexity yet. If the dataset grows substantially
(see DECISIONS.md on feeding real audit-trail traffic back into this), this
should switch to training once offline and loading a serialized model.
"""

from __future__ import annotations

from dataclasses import dataclass

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from hybrid_llm_processor.complexity.dataset import ComplexityExample, build_complexity_dataset

ComplexityLabel = str  # "simple" | "complex"


@dataclass
class ComplexityResult:
    label: ComplexityLabel
    confidence: float


class TaskComplexityClassifier:
    def __init__(self, examples: list[ComplexityExample] | None = None) -> None:
        examples = examples if examples is not None else build_complexity_dataset()
        self._pipeline = Pipeline(
            [
                ("tfidf", TfidfVectorizer(ngram_range=(1, 2), min_df=1, lowercase=True)),
                ("clf", LogisticRegression(max_iter=1000)),
            ]
        )
        self._pipeline.fit([e.text for e in examples], [e.label for e in examples])

    def predict(self, text: str) -> ComplexityResult:
        if not text.strip():
            return ComplexityResult(label="simple", confidence=1.0)
        probabilities = self._pipeline.predict_proba([text])[0]
        classes = self._pipeline.classes_
        best_index = probabilities.argmax()
        return ComplexityResult(label=classes[best_index], confidence=float(probabilities[best_index]))
