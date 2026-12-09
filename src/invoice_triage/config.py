"""Runtime configuration for the invoice intake pipeline."""
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    root: Path = REPO_ROOT
    master_data: Path = REPO_ROOT / "master_data"
    ledger_path: Path = REPO_ROOT / "ledger" / "invoices.db"

    # Money tolerance: anything under one piastre is rounding, not a mismatch.
    tolerance_abs: float = 0.01
    # Extraction retries: transient read failures get another attempt.
    max_attempts: int = 3
    backoff_base_s: float = 0.25
    pdf_timeout_s: float = 10.0
    # Invoices older than this (or dated in the future) need a human.
    date_window_days: int = 90


DEFAULT = Config()
