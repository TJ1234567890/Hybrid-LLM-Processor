import asyncio
import subprocess
import sys

import pytest

from hybrid_llm_processor.eval import ResourceMonitor

pytestmark = pytest.mark.unit


async def test_monitor_aggregates_child_process_cpu_usage():
    """Regression test for a real bug found via load testing: launching
    `python -m uvicorn` on this machine spawns a parent launcher process plus
    a separate child that does the actual ASGI/Presidio work, so monitoring
    only the root pid silently reported ~0% CPU for a server genuinely under
    load (see DECISIONS.md). Spawns a real CPU-busy child process and
    confirms the monitor's aggregated number actually reflects it -- the
    previous (root-only) implementation would fail this test, since the
    "workload" happens entirely in the child, not the process being awaited.
    """
    busy_child = subprocess.Popen(
        [sys.executable, "-c", "import time\nend = time.time() + 1.5\nwhile time.time() < end: pass"]
    )
    try:
        async with ResourceMonitor(interval_s=0.1) as monitor:
            await asyncio.sleep(1.2)
    finally:
        busy_child.wait(timeout=5)

    summary = monitor.summary()
    assert summary.mean_cpu_percent > 5.0, (
        f"expected the busy child's CPU usage to show up in the aggregate, got "
        f"{summary.mean_cpu_percent}% -- monitor may only be watching the root pid again"
    )


async def test_monitor_collects_samples_during_workload():
    async with ResourceMonitor(interval_s=0.05) as monitor:
        await asyncio.sleep(0.25)
    summary = monitor.summary()
    assert summary.samples >= 2
    assert summary.mean_cpu_percent >= 0.0
    assert summary.mean_memory_rss_mb > 0.0
    assert summary.peak_memory_rss_mb >= summary.mean_memory_rss_mb


async def test_summary_with_no_samples_is_zeroed():
    monitor = ResourceMonitor(interval_s=10.0)
    summary = monitor.summary()
    assert summary.samples == 0
    assert summary.mean_cpu_percent == 0.0
    assert summary.peak_memory_rss_mb == 0.0
