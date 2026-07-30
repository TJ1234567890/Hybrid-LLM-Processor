"""CPU/memory sampling via psutil -- the "local CPU usage" side of the cost/
resource comparison the project spec asks for. Samples a target process (by
default the current one; pass the server subprocess's pid to measure the
actual FastAPI/router/Presidio process during a load test) at a fixed
interval while used as an async context manager around the workload.

Aggregates the WHOLE process tree (the root pid plus all descendants), not
just the root pid alone, and reuses the SAME psutil.Process object per pid
across samples. Two real bugs found via load testing, both fixed here:

1. Launching `python -m uvicorn` on this machine produces two processes -- a
   parent launcher and a separate child that does the actual ASGI/Presidio
   work -- so watching only the root pid measured the idle launcher and
   silently reported ~0% CPU for a server demonstrably under load.
2. `psutil.Process.cpu_percent()` tracks its delta baseline on the Process
   *object instance*, not the OS pid -- calling `.children(recursive=True)`
   fresh on every sample (as an initial fix did) constructs a brand-new
   Process object for the same child pid each time, so every call looks like
   a first call, which psutil always reports as a meaningless 0.0. Fixed by
   caching one Process object per pid for the monitor's whole lifetime.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import psutil


@dataclass
class ResourceSample:
    timestamp_s: float
    cpu_percent: float
    memory_rss_mb: float


@dataclass
class ResourceSummary:
    samples: int
    mean_cpu_percent: float
    peak_cpu_percent: float
    mean_memory_rss_mb: float
    peak_memory_rss_mb: float


class ResourceMonitor:
    def __init__(self, pid: int | None = None, *, interval_s: float = 0.5) -> None:
        self._root_pid = pid if pid is not None else psutil.Process().pid
        self._interval_s = interval_s
        self._samples: list[ResourceSample] = []
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        # One long-lived psutil.Process per pid -- cpu_percent()'s internal
        # delta baseline lives on this object, so it must be reused, never
        # recreated, across samples for the same pid.
        self._tracked: dict[int, psutil.Process] = {}

    def _refresh_tracked_processes(self) -> list[psutil.Process]:
        try:
            root = psutil.Process(self._root_pid)
            current_pids = {self._root_pid} | {c.pid for c in root.children(recursive=True)}
        except psutil.NoSuchProcess:
            self._tracked.clear()
            return []

        for new_pid in current_pids - self._tracked.keys():
            try:
                proc = psutil.Process(new_pid)
                proc.cpu_percent(interval=None)  # prime: first call is meaningless, discard it
                self._tracked[new_pid] = proc
            except psutil.NoSuchProcess:
                continue

        for gone_pid in self._tracked.keys() - current_pids:
            del self._tracked[gone_pid]

        return list(self._tracked.values())

    async def __aenter__(self) -> "ResourceMonitor":
        self._refresh_tracked_processes()
        self._stop.clear()
        self._task = asyncio.create_task(self._sample_loop())
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._stop.set()
        if self._task is not None:
            await self._task

    async def _sample_loop(self) -> None:
        started = time.monotonic()
        while not self._stop.is_set():
            procs = self._refresh_tracked_processes()
            if not procs:
                break
            total_cpu = 0.0
            total_mem_mb = 0.0
            for p in procs:
                try:
                    total_cpu += p.cpu_percent(interval=None)
                    total_mem_mb += p.memory_info().rss / (1024 * 1024)
                except psutil.NoSuchProcess:
                    continue
            self._samples.append(
                ResourceSample(
                    timestamp_s=time.monotonic() - started,
                    cpu_percent=total_cpu,
                    memory_rss_mb=total_mem_mb,
                )
            )
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval_s)
            except TimeoutError:
                pass

    def summary(self) -> ResourceSummary:
        if not self._samples:
            return ResourceSummary(0, 0.0, 0.0, 0.0, 0.0)
        cpu_values = [s.cpu_percent for s in self._samples]
        mem_values = [s.memory_rss_mb for s in self._samples]
        return ResourceSummary(
            samples=len(self._samples),
            mean_cpu_percent=sum(cpu_values) / len(cpu_values),
            peak_cpu_percent=max(cpu_values),
            mean_memory_rss_mb=sum(mem_values) / len(mem_values),
            peak_memory_rss_mb=max(mem_values),
        )
