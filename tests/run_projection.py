"""Byte projections for the published run artifacts."""

import re
from pathlib import Path


def project_run(directory: Path) -> tuple[bytes, bytes]:
    # Preserve the original formatting, including any final newline.
    metrics = re.sub(
        rb'("(?:wall_clock_s|latency_p50_ms|latency_p95_ms)"\s*:\s*)[0-9.eE+-]+',
        rb'\1"<timing>"',
        (directory / "metrics.json").read_bytes(),
    )
    return metrics, (directory / "digest.md").read_bytes()
