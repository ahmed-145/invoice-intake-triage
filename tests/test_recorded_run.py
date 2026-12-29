import json
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

from run_projection import project_run

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests/golden"
FIRST = "2026-12-09-run-1"
SECOND = "2026-12-09-run-2-rerun"
sys.path.insert(0, str(ROOT / "src"))

from invoice_triage.config import Config
from invoice_triage.make_fixtures import write_fixtures
from invoice_triage.ledger import Ledger
from invoice_triage.pipeline import approve, reject, run


def replay_metrics(data):
    metrics = json.loads(data)
    for key in ("cpu_s", "latency_max_ms", "ledger_bytes"):
        del metrics[key]
    return metrics


def replay_digest(data):
    # Fresh runs issue new approval tokens and report local resource usage.
    data = re.sub(rb"`[\w-]{12}`", b"`<token>`", data)
    return b"\n".join(
        line for line in data.splitlines()
        if not line.startswith((b"| Wall clock |", b"| CPU time |",
                                b"| Per-invoice latency ", b"| Ledger size |"))
    )


class RecordedRunTests(unittest.TestCase):
    def test_published_artifacts_match_golden_bytes(self):
        metrics, digest = project_run(ROOT / "runs" / FIRST)
        self.assertEqual(metrics, (GOLDEN / "metrics-normalized.json").read_bytes())
        self.assertEqual(digest, (GOLDEN / "digest.md").read_bytes())

    def test_full_inbox_and_redelivery(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            inbox = tmp / "inbox"
            write_fixtures(inbox, tmp / "expected.csv")
            cfg = Config(master_data=ROOT / "master_data", ledger_path=tmp / "ledger/invoices.db")
            args = (cfg.ledger_path, date(2026, 12, 9), 10000.0, cfg)
            payload = run(inbox, tmp, FIRST, *args)

            # docs/run-log.md records two human decisions before redelivery.
            tokens = {i["invoice_no"]: i["approval_token"] for i in payload["items"]
                      if i["approval_token"]}
            self.assertTrue(approve(tokens["INV-2026-1102"], "Reviewer", None,
                                    cfg.ledger_path, cfg)["ok"])
            self.assertTrue(reject(tokens["INV-2026-1107"], "Reviewer", "Quantity mismatch",
                                   cfg.ledger_path)["ok"])
            ledger = Ledger(cfg.ledger_path)
            before = ledger.all_rows()
            run(inbox, tmp, SECOND, *args)
            self.assertEqual(before, ledger.all_rows())

            metrics, digest = project_run(tmp / FIRST)
            first = replay_metrics(metrics)
            for key, count in dict(emails=26, posted=9, pending_approval=3, exceptions=11,
                                   dead_letters=2, skipped_duplicate_delivery=1).items():
                self.assertEqual(first[key], count, key)
            second = replay_metrics(project_run(tmp / SECOND)[0])
            self.assertEqual(second["emails"], 26)
            self.assertEqual(second["skipped_duplicate_delivery"], 26)
            self.assertEqual(second["posted"], 0)
            self.assertEqual(second["dead_letters"], 0)
            self.assertEqual(replay_digest(project_run(tmp / SECOND)[1]),
                             replay_digest(project_run(ROOT / "runs" / SECOND)[1]))
            self.assertEqual(second, replay_metrics(project_run(ROOT / "runs" / SECOND)[0]))
            self.assertEqual(first, replay_metrics((GOLDEN / "metrics-normalized.json").read_bytes()))
            self.assertEqual(replay_digest(digest), replay_digest((GOLDEN / "digest.md").read_bytes()))
