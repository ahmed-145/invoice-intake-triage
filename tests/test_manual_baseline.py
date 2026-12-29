import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ManualBaselineTests(unittest.TestCase):
    def test_documented_steps_removed(self):
        baseline = (ROOT / "docs/manual-baseline.md").read_text(encoding="utf-8")
        manual, rest = baseline.split("## The automated path")
        automated, totals = rest.split("## The count")
        steps = re.findall(r"^\| (\d+) \|", manual, re.MULTILINE)
        reviews = re.findall(r"\((\d+)\) \| (\d+):", automated)
        rows = {
            cells[0]: cells[1:]
            for line in totals.splitlines() if line.startswith("| ")
            for cells in [[cell.strip() for cell in line.strip("|").split("|")]]
        }
        invoices = int(rows["Invoices"][0])
        self.assertEqual((invoices, len(steps)), (25, 11))
        self.assertEqual(sum(int(n) for n, _ in reviews), 16)
        self.assertEqual({cost for _, cost in reviews}, {"3"})
        before = invoices * len(steps)
        after = sum(int(n) * int(cost) for n, cost in reviews)
        removed = before - after
        self.assertEqual((before, after, removed), (275, 48, 227))
        self.assertEqual(rows["Human steps"], [str(before), str(after)])
        self.assertEqual(rows["Steps removed"][1].split()[0], str(removed))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        claims = re.findall(r"(\d+) of (\d+) manual steps removed", readme)
        self.assertEqual(set(claims), {(str(removed), str(before))})
