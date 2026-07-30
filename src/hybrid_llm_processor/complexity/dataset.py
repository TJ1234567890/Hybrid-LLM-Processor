"""Labeled seed dataset for task-complexity classification.

"simple" = a small local model (LLaMA 8B-class) answers this about as well as
a frontier model would -- short factual/definitional/lookup-style questions.
"complex" = benefits from a stronger model -- multi-step reasoning, code
generation/review, long-form analysis, synthesis across constraints.

This is a small *seed* set (40 examples), not a finished benchmark. Per the
project's data-gathering design (the audit trail accumulates real routing
history), the intended path is to grow this from real traffic over time and
retrain -- see DECISIONS.md, "Complexity-aware routing."
"""

from __future__ import annotations

from pydantic import BaseModel

ComplexityLabel = str  # "simple" | "complex"

_RAW_EXAMPLES: list[tuple[str, str, ComplexityLabel]] = [
    ("simple-1", "What is the capital of France?", "simple"),
    ("simple-2", "Define photosynthesis in one sentence.", "simple"),
    ("simple-3", "What year did World War II end?", "simple"),
    ("simple-4", "How many continents are there?", "simple"),
    ("simple-5", "What's 15 times 12?", "simple"),
    ("simple-6", "Translate 'hello' to Spanish.", "simple"),
    ("simple-7", "What's the boiling point of water in Celsius?", "simple"),
    ("simple-8", "Who wrote Romeo and Juliet?", "simple"),
    ("simple-9", "What day comes after Monday?", "simple"),
    ("simple-10", "Is the sun a star?", "simple"),
    ("simple-11", "What's a synonym for happy?", "simple"),
    ("simple-12", "How many legs does a spider have?", "simple"),
    ("simple-13", "What's the chemical symbol for gold?", "simple"),
    ("simple-14", "Convert 10 miles to kilometers.", "simple"),
    ("simple-15", "What color is the sky on a clear day?", "simple"),
    ("simple-16", "Name three primary colors.", "simple"),
    ("simple-17", "What's the plural of 'mouse'?", "simple"),
    ("simple-18", "How many days are in a leap year?", "simple"),
    ("simple-19", "What's the freezing point of water in Fahrenheit?", "simple"),
    ("simple-20", "Who painted the Mona Lisa?", "simple"),
    ("complex-1", "Write a Python function that finds the longest palindromic substring and explain its time complexity.", "complex"),
    ("complex-2", "Compare and contrast Keynesian and Austrian economic policy, with historical examples of each.", "complex"),
    ("complex-3", "Analyze the causes of the 2008 financial crisis and propose three regulatory reforms that could have prevented it.", "complex"),
    ("complex-4", "Design a database schema for a multi-tenant SaaS application with role-based access control.", "complex"),
    ("complex-5", "Explain step by step how a transformer computes self-attention, including the underlying math.", "complex"),
    ("complex-6", "Write a persuasive essay arguing for or against universal basic income, addressing counterarguments.", "complex"),
    ("complex-7", "Debug this recursive function and explain why it causes a stack overflow for large inputs.", "complex"),
    ("complex-8", "Given these three constraints, design an algorithm that satisfies all of them and analyze its complexity.", "complex"),
    ("complex-9", "Summarize the plot, themes, and literary devices used across all three acts of this play.", "complex"),
    ("complex-10", "Plan a multi-step migration strategy for moving a monolithic app to microservices, considering downtime risk.", "complex"),
    ("complex-11", "Write a detailed comparison of TCP and QUIC, covering handshake, congestion control, and use cases.", "complex"),
    ("complex-12", "Refactor this code for readability and performance, then explain each change you made and why.", "complex"),
    ("complex-13", "Draft a technical design document for a distributed rate limiter across multiple data centers.", "complex"),
    ("complex-14", "Analyze this dataset's trends and propose a statistical model that could explain the observed pattern.", "complex"),
    ("complex-15", "Explain the tradeoffs between eventual consistency and strong consistency, with concrete examples.", "complex"),
    ("complex-16", "Write a step-by-step proof that the square root of 2 is irrational.", "complex"),
    ("complex-17", "Design a caching strategy for a high-traffic API that balances freshness and load reduction.", "complex"),
    ("complex-18", "Critique this system architecture diagram and suggest improvements for fault tolerance.", "complex"),
    ("complex-19", "Explain the differences between REST, GraphQL, and gRPC, and when you'd choose each for a new project.", "complex"),
    ("complex-20", "Walk through how you would diagnose and fix a memory leak in a long-running Node.js service.", "complex"),
]


class ComplexityExample(BaseModel):
    id: str
    text: str
    label: ComplexityLabel


def build_complexity_dataset() -> list[ComplexityExample]:
    return [ComplexityExample(id=i, text=t, label=label) for i, t, label in _RAW_EXAMPLES]
