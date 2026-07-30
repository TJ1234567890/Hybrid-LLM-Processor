"""Cross-validated accuracy of the task-complexity classifier -- measured, not
assumed, matching the same standard as the PII F1 evaluation. With only 40
seed examples a single train/test split would be noisy and would also throw
away training data the deployed classifier needs, so this uses stratified
5-fold cross-validation instead: every example gets used for both training
and evaluation (in different folds), and the reported accuracy is the mean
across folds.

Usage: .venv/Scripts/python.exe scripts/run_complexity_eval.py
"""

from __future__ import annotations

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import Pipeline

from hybrid_llm_processor.complexity import build_complexity_dataset


def main() -> None:
    examples = build_complexity_dataset()
    texts = [e.text for e in examples]
    labels = [e.label for e in examples]

    pipeline = Pipeline(
        [
            ("tfidf", TfidfVectorizer(ngram_range=(1, 2), min_df=1, lowercase=True)),
            ("clf", LogisticRegression(max_iter=1000)),
        ]
    )

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    scores = cross_val_score(pipeline, texts, labels, cv=cv, scoring="accuracy")

    print(f"Dataset: {len(examples)} examples ({labels.count('simple')} simple, "
          f"{labels.count('complex')} complex)")
    print(f"5-fold stratified CV accuracy per fold: {[round(s, 3) for s in scores]}")
    print(f"Mean accuracy: {scores.mean():.3f} (+/- {scores.std():.3f})")


if __name__ == "__main__":
    main()
