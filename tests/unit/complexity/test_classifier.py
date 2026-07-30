import pytest

from hybrid_llm_processor.complexity import TaskComplexityClassifier

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def classifier() -> TaskComplexityClassifier:
    return TaskComplexityClassifier()


def test_empty_text_is_simple_with_full_confidence(classifier: TaskComplexityClassifier):
    result = classifier.predict("")
    assert result.label == "simple"
    assert result.confidence == 1.0


def test_obviously_simple_prompt_not_in_training_set(classifier: TaskComplexityClassifier):
    # None of these exact sentences are in the seed dataset -- this checks
    # the classifier generalizes at all, not just memorizes training text.
    result = classifier.predict("What is the capital of Japan?")
    assert result.label == "simple"


def test_obviously_complex_prompt_not_in_training_set(classifier: TaskComplexityClassifier):
    result = classifier.predict(
        "Design a fault-tolerant distributed job scheduler and explain how you would "
        "handle leader election, then analyze the tradeoffs of your approach."
    )
    assert result.label == "complex"


def test_confidence_is_a_probability():
    classifier = TaskComplexityClassifier()
    result = classifier.predict("What time is it usually dark in winter?")
    assert 0.0 <= result.confidence <= 1.0


def test_two_instances_are_independent():
    # Each instance trains its own pipeline; one instance's state must not
    # leak into another's.
    a = TaskComplexityClassifier()
    b = TaskComplexityClassifier()
    assert a.predict("What is 2 + 2?").label == b.predict("What is 2 + 2?").label
