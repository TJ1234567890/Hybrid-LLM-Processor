"""Locust load test against the real FastAPI service (see DECISIONS.md, "Load-
testing tool: Locust"). Run with the server already up:

    .venv/Scripts/python.exe -m uvicorn hybrid_llm_processor.api.main:app --port 8000 &
    .venv/Scripts/locust.exe -f tests/load/locustfile.py --host http://127.0.0.1:8000 \
        --headless --users 50 --spawn-rate 10 --run-time 60s --csv reports/locust_run

NOTE: as long as `settings.cloud_provider` is unset (money gate pending), every
"cloud"-routed request is actually served by StubCloudClient -- these numbers
characterize the routing/guardrail/detector overhead honestly, but do NOT
represent real provider network latency. Re-run once a real client is wired in.
"""

from __future__ import annotations

import random

from locust import HttpUser, between, task

from hybrid_llm_processor.eval import build_default_dataset

_DATASET = build_default_dataset()
_PROMPTS = [example.text for example in _DATASET if example.text.strip()]


class HybridProcessorUser(HttpUser):
    wait_time = between(0.1, 0.5)

    @task
    def process_prompt(self) -> None:
        prompt = random.choice(_PROMPTS)
        self.client.post("/process", json={"prompt": prompt}, name="/process")

    @task(1)
    def health(self) -> None:
        self.client.get("/health", name="/health")
