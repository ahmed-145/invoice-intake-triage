"""Render the run digest as Markdown and HTML."""
from __future__ import annotations

import html
from collections import defaultdict
from pathlib import Path


def _money(value: float | None, currency: str = "EGP") -> str:
    if value is None:
        return "-"
    return f"{value:,.2f} {currency}"


def _md_table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        out.append("| " + " | ".join(str(c) for c in row) + " |")
    return "\n".join(out)


def _html_table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def build(run: dict) -> tuple[str, str]:
    items = run["items"]
    metrics = run["metrics"]
    skipped = [i for i in items if i.get("skipped_duplicate_delivery")]
    active = [i for i in items if not i.get("skipped_duplicate_delivery")]
    by_status: dict = defaultdict(list)
    for item in active:
        by_status[item["status"]].append(item)

    posted = by_status.get("POSTED", [])
    pending = by_status.get("PENDING_APPROVAL", [])
    exceptions = by_status.get("EXCEPTION", [])
    dead = by_status.get("DEAD_LETTER", [])

    reasons: dict = defaultdict(list)
    for item in exceptions + dead:
        reasons[item["reason_code"]].append(item)

    md = [f"# Invoice intake run {run['run_id']}", ""]
    md.append(f"As-of date `{run['as_of']}` · approval threshold "
              f"`{_money(run['threshold'])}` · emails processed **{len(items)}**")
    md.append("")
    md.append(_md_table(
        ["Outcome", "Invoices", "Notes"],
        [
            ["Posted", len(posted), "clean and below the approval threshold"],
            ["Waiting for approval", len(pending), "clean, at or above the threshold"],
            ["Exception", len(exceptions), "failed a validation check"],
            ["Dead letter", len(dead), "unreadable after retries"],
            ["Duplicate delivery skipped", len(skipped), "same attachment hash seen before"],
        ],
    ))
    md.append("")

    if posted:
        md.append("## Posted")
        md.append("")
        md.append(_md_table(
            ["Invoice", "Supplier", "PO", "Total", "Attempts"],
            [[i["invoice_no"], i["supplier_name"], i["po_number"] or "-",
              _money(i["total"], i["currency"]), i["attempts"]] for i in posted],
        ))
        md.append("")

    if pending:
        md.append("## Waiting for a human")
        md.append("")
        md.append("Nothing below has been posted. Approve or reject with the token.")
        md.append("")
        md.append(_md_table(
            ["Invoice", "Supplier", "Total", "Approval token"],
            [[i["invoice_no"], i["supplier_name"], _money(i["total"], i["currency"]),
              f"`{i['approval_token']}`"] for i in pending],
        ))
        md.append("")

    if reasons:
        md.append("## Why invoices were held")
        md.append("")
        for code in sorted(reasons, key=lambda c: -len(reasons[c])):
            group = reasons[code]
            md.append(f"### {code} ({len(group)})")
            md.append("")
            rows = []
            for i in group:
                detail = ", ".join(f"{k}={v}" for k, v in (i.get("reason_detail") or {}).items())
                rows.append([i["invoice_no"], i["supplier_name"] or "-", i["attempts"], detail])
            md.append(_md_table(["Invoice", "Supplier", "Attempts", "Detail"], rows))
            md.append("")

    md.append("## Run metrics")
    md.append("")
    md.append(_md_table(
        ["Metric", "Value"],
        [
            ["Wall clock", f"{metrics['wall_clock_s']:.2f} s"],
            ["CPU time", f"{metrics['cpu_s']:.2f} s"],
            ["Per-invoice latency p50 / p95", f"{metrics['latency_p50_ms']:.0f} ms / {metrics['latency_p95_ms']:.0f} ms"],
            ["Retries used", metrics["retries_used"]],
            ["Attachments read", metrics["attachments"]],
            ["Ledger size", f"{metrics['ledger_bytes'] / 1024:.1f} KB"],
        ],
    ))
    md.append("")
    cum = run["cumulative"]
    md.append("## Ledger after this run")
    md.append("")
    md.append(_md_table(
        ["Status", "Invoices", "Value"],
        [[status, v["count"], _money(v["value"])] for status, v in sorted(cum.items())],
    ))
    md.append("")
    markdown = "\n".join(md)

    sections = []
    sections.append(f"<h1>Invoice intake run {run['run_id']}</h1>")
    sections.append(f"<p class='sub'>As-of {run['as_of']} · approval threshold "
                    f"{_money(run['threshold'])} · {len(items)} emails processed</p>")
    sections.append("<h2>Outcome</h2>" + _html_table(
        ["Outcome", "Invoices"],
        [["Posted", len(posted)], ["Waiting for approval", len(pending)],
         ["Exception", len(exceptions)], ["Dead letter", len(dead)],
         ["Duplicate delivery skipped", len(skipped)]],
    ))
    if posted:
        sections.append("<h2>Posted</h2>" + _html_table(
            ["Invoice", "Supplier", "PO", "Total"],
            [[i["invoice_no"], i["supplier_name"], i["po_number"] or "-",
              _money(i["total"], i["currency"])] for i in posted],
        ))
    if pending:
        sections.append("<h2>Waiting for a human</h2>" + _html_table(
            ["Invoice", "Supplier", "Total", "Approval token"],
            [[i["invoice_no"], i["supplier_name"], _money(i["total"], i["currency"]),
              i["approval_token"]] for i in pending],
        ))
    if reasons:
        rows = [[code, len(group), ", ".join(i["invoice_no"] for i in group)]
                for code, group in sorted(reasons.items(), key=lambda kv: -len(kv[1]))]
        sections.append("<h2>Why invoices were held</h2>" + _html_table(
            ["Reason code", "Count", "Invoices"], rows))
    sections.append("<h2>Run metrics</h2>" + _html_table(
        ["Metric", "Value"],
        [["Wall clock", f"{metrics['wall_clock_s']:.2f} s"],
         ["CPU time", f"{metrics['cpu_s']:.2f} s"],
         ["p50 / p95 latency", f"{metrics['latency_p50_ms']:.0f} / {metrics['latency_p95_ms']:.0f} ms"],
         ["Retries used", metrics["retries_used"]],
         ["Attachments read", metrics["attachments"]],
         ["Ledger size", f"{metrics['ledger_bytes'] / 1024:.1f} KB"]],
    ))
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Invoice intake run {run['run_id']}</title>
<style>
 body {{ font: 15px/1.5 -apple-system, "Segoe UI", Roboto, sans-serif; margin: 40px auto; max-width: 900px; color: #1d1d1f; }}
 h1 {{ font-size: 24px; margin-bottom: 4px; }}
 h2 {{ font-size: 16px; margin-top: 32px; text-transform: uppercase; letter-spacing: .06em; color: #555; }}
 .sub {{ color: #666; margin-top: 0; }}
 table {{ border-collapse: collapse; width: 100%; margin-top: 8px; }}
 th, td {{ border-bottom: 1px solid #e5e5e7; padding: 7px 10px; text-align: left; font-size: 14px; }}
 th {{ background: #f5f5f7; font-weight: 600; }}
 code {{ background: #f5f5f7; padding: 1px 5px; border-radius: 4px; }}
</style></head><body>
{''.join(sections)}
</body></html>"""
    return markdown, document


def write(run: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    markdown, document = build(run)
    md_path = out_dir / "digest.md"
    html_path = out_dir / "digest.html"
    md_path.write_text(markdown, encoding="utf-8")
    html_path.write_text(document, encoding="utf-8")
    return md_path, html_path
