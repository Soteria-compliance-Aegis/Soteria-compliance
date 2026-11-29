"""Client-delivery CLI: scan one public URL and export a one-page audit summary.

    python audit_cli.py https://acme.com
    python audit_cli.py --url https://acme.com/privacy --company "Acme, Inc."

The scanner probes the target's privacy, security/trust and AI/terms pages, then
grades the resulting document against the four frameworks a US buyer reviews:
California ADMT/CCPA, Colorado SB 26-189, NYC Local Law 144 and Texas TRAIGA.
Every run writes one Markdown page, one machine-readable JSON file and one
self-contained HTML executive report, all named after the client and the run
time. The HTML carries print-to-PDF CSS, so it prints to a clean A4 PDF from
any browser; if WeasyPrint is importable a PDF is written next to it as well.

Pass ``--teaser`` for cold-outreach prospecting: the scan runs exactly as above,
then only a 120-150 word plain-text teardown is printed to stdout, naming the
top gaps and the missing disclosure without the remediation steps, so it can be
pasted straight into an email. Add ``--teaser-pdf`` to write that teaser as a
strict one-page executive PDF (``<out-dir>/<company>_teaser_audit.pdf``) built
by the shared WeasyPrint template, ready to attach to the same email.

Pass ``--batch prospects.csv`` for prospecting at list scale. Every row is
audited, its branded PDF lands in ``output/reports/{company_slug}_audit.pdf``,
and a ready-to-send plain-text email is drafted from the shared teaser service.
The master ``output/outreach_ready.csv`` carries the prospect details, readiness
score, PDF path and email subject/body; per-row failures are logged to
``output/batch_errors.csv`` and never stop the batch.

Technical AI risk assessment, not legal advice.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

import auditor
import fetcher
import scraper
from diff_engine import FRAMEWORKS
from rules import NA_STATUS
from app.services.teaser import (
    from_summary as teaser_report_from_summary,
    render_teaser_pdf,
)

# The four frameworks this deliverable covers, in the order clients read them.
FRAMEWORK_ORDER: tuple[str, ...] = (
    "ccpa_admt",
    "colorado_sb26_189",
    "nyc_ll144",
    "texas_traiga",
)
FRAMEWORK_LABELS: dict[str, str] = {
    "ccpa_admt": "CA ADMT / CCPA",
    "colorado_sb26_189": "CO SB 26-189",
    "nyc_ll144": "NYC LL 144",
    "texas_traiga": "Texas TRAIGA",
}
REPORT_TITLE = "Soteria AI Compliance Readiness Audit"
REPORT_NOTE = (
    "Operational readiness assessment, not formal legal advice. Upcoming 2027 "
    "obligations are framed as buyer vendor-review blockers, not present violations."
)
MAX_MARKDOWN_ACTIONS = 3

# Batch prospecting: one CSV row -> one audit, one PDF, one outreach email.
DEFAULT_BATCH_CSV = "prospects.csv"
DEFAULT_BATCH_TIMEOUT = 15.0
MIN_PROSPECT_CHARS = 100
EMAIL_MAX_GAPS = 2

BATCH_COLUMNS: tuple[str, ...] = (
    "company_name",
    "website_url",
    "privacy_policy_url",
    "founder_name",
    "founder_email",
)
OUTREACH_COLUMNS: tuple[str, ...] = (
    *BATCH_COLUMNS,
    "readiness_score",
    "readiness_verdict",
    "top_gaps",
    "pdf_path",
    "email_subject",
    "email_body",
)
ERROR_COLUMNS: tuple[str, ...] = ("company_name", "website_url", "stage", "error")

# A cold email carrying a URL reads as a link drop, and Gmail scores it down.
_LINK_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)

STATUS_RANK = {"Fail": 0, "Warning": 1, "Pass": 2, NA_STATUS: 3}
SEVERITY_RANK = {"High": 0, "Medium": 1, "Low": 2, "None": 3}

# 30-day audit sprint: each severity lands in its own delivery window, and the
# last window is always the re-scan a buyer asks for before signature.
ROADMAP_PHASES: dict[str, tuple[str, str]] = {
    "High": ("Days 1–7", "Contain"),
    "Medium": ("Days 8–14", "Disclose"),
    "Low": ("Days 15–21", "Prove"),
}
ROADMAP_CLOSE = {
    "window": "Days 22–30",
    "phase": "Sign off",
    "framework": "All four frameworks",
    "severity": "",
    "fix": "Re-run the Soteria scan on the same URL and hand the refreshed report to buyers.",
    "owner": "Soteria + client QA",
    "proof": "A fresh report scores 90+/100 with every High item reading Pass.",
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Scan a public URL and export a client-ready audit summary for "
            "CA ADMT/CCPA, Colorado SB 26-189, NYC LL 144 and Texas TRAIGA."
        )
    )
    parser.add_argument("target", nargs="?", metavar="URL", help="Public URL to audit")
    parser.add_argument(
        "--url",
        dest="url_option",
        metavar="URL",
        help="Target URL to audit; same as passing it positionally",
    )
    parser.add_argument(
        "--company",
        metavar="NAME",
        help="Client name for the report (default: derived from the target host)",
    )
    parser.add_argument(
        "--out-dir",
        default="output",
        metavar="DIR",
        help="Directory for the Markdown, JSON, HTML and PDF exports (default: output)",
    )
    parser.add_argument(
        "--teaser",
        action="store_true",
        help=(
            "Print a 120-150 word plain-text teardown for cold outreach instead of "
            "writing the Markdown, JSON, HTML and PDF exports"
        ),
    )
    parser.add_argument(
        "--teaser-pdf",
        action="store_true",
        help=(
            "Also write the strict one-page executive teaser PDF "
            "(<out-dir>/<company>_teaser_audit.pdf) for cold outreach"
        ),
    )
    parser.add_argument(
        "--batch",
        nargs="?",
        const=DEFAULT_BATCH_CSV,
        metavar="CSV",
        help=(
            "Audit every prospect in a CSV (company_name, website_url, "
            "privacy_policy_url, founder_name, founder_email); writes PDFs to "
            "<out-dir>/reports and outreach_ready.csv plus batch_errors.csv"
        ),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_BATCH_TIMEOUT,
        metavar="SECONDS",
        help=(
            "Per-request network timeout for --batch "
            f"(default: {DEFAULT_BATCH_TIMEOUT:g})"
        ),
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=scraper.DEFAULT_MAX_CHARS,
        help=f"Truncate the scanned document to this many characters (default: {scraper.DEFAULT_MAX_CHARS})",
    )
    return parser.parse_args(argv)


def validate_target(raw: str) -> str:
    """Normalise the URL and refuse non-public targets (same guard as the API)."""
    return fetcher.validate_public_url(raw)


def company_from_url(url: str) -> str:
    host = (urlparse(url).hostname or url).lower()
    if host.startswith("www."):
        host = host[4:]
    return host or "Client"


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:40] or "client"


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip(" ,.;:-") + "…"


def _cell(text: str) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


def _observed(finding: dict) -> bool:
    """False when the auditor synthesised this entry because the model graded nothing."""
    note = str(finding.get("remediation_note") or "").lower()
    return "returned no finding" not in note


def _finding_or_default(by_id: dict[str, dict], framework_id: str) -> dict:
    finding = by_id.get(framework_id)
    if isinstance(finding, dict):
        return finding if _observed(finding) else {**finding, "_assumed": True}
    # No finding came back for this framework. Warning keeps the report
    # conservative, but ``_assumed`` marks it so teaser and roadmap text never
    # invent a specific missing disclosure the audit did not actually observe.
    return {
        "regulation": FRAMEWORKS[framework_id]["name"],
        "regulation_id": framework_id,
        "status": "Warning",
        "severity": "Medium",
        "evidence_quote": "",
        "remediation_note": "The audit returned no finding for this framework; review manually.",
        "remediation_plan": {},
        "_assumed": True,
    }


def _status(finding: dict) -> str:
    """A finding's status, defaulting to Warning when the model omitted it."""
    return finding.get("status") or "Warning"


def select_findings(findings: list[dict]) -> list[dict]:
    """Keep the four client-delivery frameworks, in report order."""
    by_id = {
        finding["regulation_id"]: finding
        for finding in findings
        if isinstance(finding, dict) and finding.get("regulation_id")
    }
    return [_finding_or_default(by_id, framework_id) for framework_id in FRAMEWORK_ORDER]


def readiness_score(findings: list[dict]) -> int | None:
    """0-100 across in-scope frameworks; Pass=100, Warning=50, Fail=0."""
    # Only frameworks the audit actually graded are averaged: a framework the
    # model never returned is unknown, not a 50-point warning.
    graded = [
        finding
        for finding in findings
        if _status(finding) != NA_STATUS and not finding.get("_assumed")
    ]
    if not graded:
        return None
    points = sum(
        100 if _status(finding) == "Pass" else 50 if _status(finding) == "Warning" else 0
        for finding in graded
    )
    return round(points / len(graded))


def verdict_for(score: int | None) -> str:
    if score is None:
        return "Not assessed (no framework applied to the scanned pages)"
    if score >= 90:
        return "Ready for vendor review"
    if score >= 70:
        return "Minor gaps to close"
    if score >= 40:
        return "Remediation required"
    return "Not ready for vendor review"


def build_summary(
    *,
    company: str,
    target: str,
    sources: list[dict],
    document_chars: int,
    findings: list[dict],
    generated_at: datetime | None = None,
) -> dict:
    """Assemble the JSON payload the Markdown page is rendered from."""
    generated_at = generated_at or datetime.now(timezone.utc)
    selected = select_findings(findings)
    score = readiness_score(selected)

    counts = {
        "fail": sum(1 for finding in selected if _status(finding) == "Fail"),
        "warning": sum(1 for finding in selected if _status(finding) == "Warning"),
        "pass": sum(1 for finding in selected if _status(finding) == "Pass"),
        "outOfScope": sum(1 for finding in selected if _status(finding) == NA_STATUS),
    }

    frameworks = []
    for finding in selected:
        framework_id = finding["regulation_id"]
        meta = FRAMEWORKS[framework_id]
        frameworks.append(
            {
                "id": framework_id,
                "label": FRAMEWORK_LABELS[framework_id],
                "name": finding.get("regulation") or meta["name"],
                "deadline": meta["deadline"],
                "status": _status(finding),
                "severity": finding.get("severity", "Medium"),
                "evidenceQuote": finding.get("evidence_quote", ""),
                "remediation": finding.get("remediation_note", ""),
                "remediationPlan": finding.get("remediation_plan") or {},
                "assumed": bool(finding.get("_assumed")),
            }
        )

    open_findings = sorted(
        (item for item in frameworks if item["status"] in ("Fail", "Warning")),
        key=lambda item: (
            STATUS_RANK.get(item["status"], 4),
            SEVERITY_RANK.get(item["severity"], 4),
        ),
    )

    return {
        "report": REPORT_TITLE,
        "generatedAt": generated_at.isoformat(timespec="seconds"),
        "company": company,
        "target": target,
        "sources": sources,
        "documentChars": document_chars,
        "engine": {
            "model": auditor.MODEL,
            "scanner": "aegis-scrape",
            "frameworks": list(FRAMEWORK_ORDER),
        },
        "readiness": {
            "score": score,
            "verdict": verdict_for(score),
            "counts": counts,
        },
        "frameworks": frameworks,
        "priorityActions": [
            {
                "framework": item["label"],
                "status": item["status"],
                "severity": item["severity"],
                "remediation": item["remediation"],
                "evidence": item["evidenceQuote"],
            }
            for item in open_findings[:MAX_MARKDOWN_ACTIONS]
        ],
        "note": REPORT_NOTE,
    }


def render_markdown(summary: dict) -> str:
    """One client-ready page: score, framework table, top actions."""
    readiness = summary["readiness"]
    counts = readiness["counts"]
    score = readiness["score"]
    score_text = f"{score}/100" if score is not None else "n/a"

    lines = [
        f"# {summary['report']} — {summary['company']}",
        "",
        f"**Target:** {summary['target']}  ",
        f"**Generated:** {summary['generatedAt']}  ",
        "**Frameworks:** CA ADMT / CCPA · Colorado SB 26-189 · NYC Local Law 144 · Texas TRAIGA  ",
        f"**Scope:** {summary['note']}",
        "",
        f"## Readiness: {score_text} — {readiness['verdict']}",
        "",
        "| Framework | Status | Severity | Deadline |",
        "| --- | --- | --- | --- |",
    ]
    for item in summary["frameworks"]:
        severity = "—" if item["severity"] == "None" else item["severity"]
        lines.append(
            f"| {_cell(item['label'])} | {_cell(item['status'])} | {severity} | "
            f"{_cell(item['deadline'])} |"
        )

    lines += [
        "",
        f"**{counts['fail']} failing · {counts['warning']} warning(s) · "
        f"{counts['pass']} passing · {counts['outOfScope']} out of scope.**",
        "",
        "## Priority actions",
        "",
    ]
    actions = summary["priorityActions"]
    if not actions:
        lines.append("No open gaps in the four frameworks reviewed.")
    for index, action in enumerate(actions, start=1):
        lines.append(
            f"{index}. **{_cell(action['framework'])} — {action['status']} "
            f"({action['severity']})**: {_clip(action['remediation'], 260)}"
        )
        if action["evidence"]:
            lines.append(f"   > {_clip(action['evidence'], 220)}")

    lines += [
        "",
        "## What to do next",
        "",
        "- Close every **Fail** before the next buyer security review; treat "
        "**Warning** items as disclosure gaps, not violations.",
        "- Re-run this scan after publishing policy or product-claim changes.",
        "",
        f"*Sources scanned: {', '.join(source.get('url', '') for source in summary['sources']) or summary['target']}*",
        "",
    ]
    return "\n".join(lines)


def _severity_class(severity: str) -> str:
    return {"High": "sev-high", "Medium": "sev-medium", "Low": "sev-low"}.get(
        severity, "sev-none"
    )


def _status_class(status: str) -> str:
    return {"Fail": "st-fail", "Warning": "st-warning", "Pass": "st-pass"}.get(
        status, "st-na"
    )


def _badge(text: str, css: str) -> str:
    return f'<span class="badge {css}">{escape(text)}</span>'


def _owner_for(fix: dict) -> str:
    owners = []
    if fix.get("copyRedline"):
        owners.append("Marketing")
    if fix.get("policyOrControlPatch"):
        owners.append("Policy & Legal")
    return " + ".join(owners) or "Product Engineering"


def build_roadmap(summary: dict) -> list[dict]:
    """Turn open findings into a dated, handover-ready 30-day sprint table.

    High severity lands in days 1-7, Medium in 8-14, Low in 15-21, and the
    closing window is always the re-audit that proves the work landed. Out of
    scope and passing frameworks never appear, so the client sees only the work
    they are paying for.
    """
    open_items = sorted(
        (
            item
            for item in summary["frameworks"]
            if item["status"] in ("Fail", "Warning") and not item.get("assumed")
        ),
        key=lambda item: (
            SEVERITY_RANK.get(item.get("severity", "None"), 4),
            STATUS_RANK.get(item["status"], 4),
        ),
    )

    rows = []
    for item in open_items:
        plan = item.get("remediationPlan") or {}
        fix = plan.get("exactFix") or {}
        window, phase = ROADMAP_PHASES.get(
            item.get("severity", ""), ROADMAP_PHASES["Low"]
        )
        rows.append(
            {
                "window": window,
                "phase": phase,
                "framework": item["label"],
                "severity": item.get("severity", "Medium"),
                "fix": _clip(
                    fix.get("policyOrControlPatch")
                    or plan.get("problem")
                    or item.get("remediation")
                    or "Publish the missing disclosure.",
                    180,
                ),
                "owner": _owner_for(fix),
                "proof": _clip(
                    plan.get("prevention") or f"Re-scan reads Pass on {item['label']}.", 140
                ),
            }
        )
    rows.append(dict(ROADMAP_CLOSE))
    return rows


def build_teaser(summary: dict) -> str:
    """120-150 word plain-text teardown for cold-outreach prospecting.

    Delegates to :mod:`app.services.teaser`, the single renderer shared by the
    CLI, the dashboard API and the reporter, so outreach never drifts.
    """
    return teaser_report_from_summary(summary).cold_outreach


HTML_CSS = """
:root{--ink:#141d1a;--soft:#3f4844;--faint:#7a8291;--paper:#fbfaf7;--line:#e4dfd4;
--brass:#c08a2e;--brass-pale:#f2ddb2;--mint:#86d6c0;--fail:#8f2418;--warn:#8a5a00;
--pass:#0d5f4d;--card:#ffffff;}
*{box-sizing:border-box}
html{-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{margin:0;background:#ece8de;color:var(--ink);
font:15px/1.6 "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;}
.report{max-width:940px;margin:0 auto;background:var(--paper);padding:34px 46px 30px;}
.masthead{display:flex;justify-content:space-between;align-items:center;
border-bottom:2px solid var(--ink);padding-bottom:14px;gap:20px}
.brand{display:flex;align-items:center;gap:11px}
.mark{width:34px;height:34px;border-radius:9px;background:var(--ink);color:var(--brass-pale);
display:grid;place-items:center;font:700 17px/1 "Segoe UI",system-ui,sans-serif;letter-spacing:.02em}
.brand strong{display:block;font:600 17px/1.1 "Segoe UI",system-ui,sans-serif;letter-spacing:.14em;
text-transform:uppercase}
.brand span{display:block;font:400 11px/1.5 "Segoe UI",system-ui,sans-serif;color:var(--faint);
letter-spacing:.05em}
.stamp{font:600 10px/1.6 "Segoe UI",system-ui,sans-serif;letter-spacing:.12em;text-transform:uppercase;
color:var(--warn);border:1px solid var(--brass-pale);background:#fdf6e6;padding:3px 10px;border-radius:4px}
.title-block{margin:26px 0 20px}
.eyebrow{font:600 10px/1.6 "Segoe UI",system-ui,sans-serif;letter-spacing:.18em;text-transform:uppercase;
color:var(--brass);margin:0 0 6px}
h1{font-size:31px;line-height:1.15;margin:0 0 12px;font-weight:600;letter-spacing:-.01em}
.meta{display:grid;grid-template-columns:repeat(3,1fr);gap:2px 18px;margin:14px 0 0;
font:400 11.5px/1.5 "Segoe UI",system-ui,sans-serif;color:var(--soft)}
.meta dt{font-weight:600;color:var(--faint);text-transform:uppercase;letter-spacing:.09em;font-size:9.5px}
.meta dd{margin:0 0 8px;word-break:break-word}
.scorecard{display:grid;grid-template-columns:170px 1fr;gap:26px;align-items:center;
background:var(--card);border:1px solid var(--line);border-left:5px solid var(--brass);
padding:20px 24px;margin:0 0 26px}
.score-number{font:600 52px/1 "Segoe UI",system-ui,sans-serif;letter-spacing:-.03em}
.score-number small{font-size:17px;font-weight:400;color:var(--faint);letter-spacing:0}
.score-label{font:600 9.5px/1.6 "Segoe UI",system-ui,sans-serif;letter-spacing:.13em;
text-transform:uppercase;color:var(--faint);margin:6px 0 0}
.verdict{font-size:19px;font-weight:600;margin:0 0 8px}
.tally{margin:0 0 10px;font:400 12.5px/1.6 "Segoe UI",system-ui,sans-serif;color:var(--soft)}
.gauge{height:9px;background:#efece3;border-radius:99px;overflow:hidden;max-width:420px}
.gauge span{display:block;height:100%;background:linear-gradient(90deg,var(--brass),var(--ink))}
h2{font:600 12px/1.5 "Segoe UI",system-ui,sans-serif;letter-spacing:.15em;text-transform:uppercase;
margin:30px 0 12px;padding-bottom:7px;border-bottom:1px solid var(--line);color:var(--ink)}
table{width:100%;border-collapse:collapse;font:400 12.5px/1.5 "Segoe UI",system-ui,sans-serif}
th,td{text-align:left;vertical-align:top;padding:9px 10px;border-bottom:1px solid var(--line)}
thead th{font:600 9.5px/1.5 "Segoe UI",system-ui,sans-serif;letter-spacing:.11em;
text-transform:uppercase;color:var(--faint);border-bottom:1.5px solid var(--ink);padding-bottom:7px}
tbody th{font-weight:600}
.fw{display:block}
.fw-name{display:block;font-weight:400;font-size:10.5px;color:var(--faint);line-height:1.4;margin-top:2px}
.deadline{white-space:nowrap;color:var(--soft)}
.muted-cell{color:var(--faint);font-size:11.5px}
.badge{display:inline-block;padding:1px 9px;border-radius:99px;border:1px solid;
font:600 9.5px/1.7 "Segoe UI",system-ui,sans-serif;letter-spacing:.08em;text-transform:uppercase;
white-space:nowrap}
.sev-high{color:#7c1f14;background:#fbe9e5;border-color:#e2b4aa}
.sev-medium{color:#7a4b00;background:#fdf1dc;border-color:#e8cf9d}
.sev-low{color:#1f3d56;background:#eaf1f8;border-color:#c2d4e6}
.sev-none{color:#3f4844;background:#f1efe6;border-color:#e2ddd2}
.st-fail{color:#7c1f14;background:#fbe9e5;border-color:#d9a79b}
.st-warning{color:#7a4b00;background:#fdf3e0;border-color:#e2c489}
.st-pass{color:#0b4f40;background:#e6f3ee;border-color:#a9cdc0}
.st-na{color:#5b6560;background:#f1efe6;border-color:#ddd8cc}
.dash{color:var(--faint)}
.card{background:var(--card);border:1px solid var(--line);padding:15px 18px;margin:0 0 12px;
break-inside:avoid;page-break-inside:avoid}
.card-head{display:flex;justify-content:space-between;align-items:baseline;gap:14px;flex-wrap:wrap}
.card-head h3{margin:0;font-size:15px;font-weight:600;letter-spacing:.01em}
.card-sub{margin:3px 0 11px;font:400 11px/1.5 "Segoe UI",system-ui,sans-serif;color:var(--faint)}
blockquote{margin:0 0 12px;padding:9px 14px;border-left:3px solid var(--brass);
background:#fdfaf1;font-size:13.5px;font-style:italic;color:#2f3630}
blockquote::before{content:"Policy text";display:block;font:600 8.5px/1.6 "Segoe UI",system-ui,sans-serif;
letter-spacing:.14em;text-transform:uppercase;color:var(--brass);font-style:normal;margin-bottom:3px}
dl.findings{margin:0;display:grid;gap:7px}
dl.findings dt{font:600 9px/1.7 "Segoe UI",system-ui,sans-serif;letter-spacing:.12em;
text-transform:uppercase;color:var(--faint)}
dl.findings dd{margin:0;font-size:12.5px;line-height:1.55;color:var(--soft)}
code{display:block;background:#f4f1e8;border:1px solid var(--line);padding:7px 9px;
font:400 11.5px/1.5 "SFMono-Regular",Consolas,monospace;color:var(--ink);white-space:pre-wrap}
.empty{margin:0 0 11px;font-size:12px;color:var(--faint);font-style:italic}
.clean{margin:0;padding:14px 16px;background:#eaf4ef;border:1px solid #b9d6c9;font-size:13px}
.note{font-size:11.5px;line-height:1.6;color:var(--soft);background:#f4f1e8;
border:1px solid var(--line);padding:13px 16px;margin-top:26px}
.note p{margin:0 0 6px}
.note p:last-child{margin:0}
footer{margin-top:24px;padding-top:12px;border-top:1px solid var(--line);
display:flex;justify-content:space-between;gap:16px;
font:400 9.5px/1.6 "Segoe UI",system-ui,sans-serif;letter-spacing:.07em;
text-transform:uppercase;color:var(--faint)}
@media print{
  @page{size:A4;margin:15mm 13mm 19mm;
    @bottom-left{content:"Soteria \2014 AI compliance assurance";
      font:400 8pt/1.4 "Segoe UI",system-ui,sans-serif;letter-spacing:.04em;color:#7a8291}
    @bottom-right{content:"Page " counter(page) " of " counter(pages);
      font:400 8pt/1.4 "Segoe UI",system-ui,sans-serif;color:#7a8291}}
  body{background:#fff;font-size:10.5pt;line-height:1.5}
  .report{max-width:none;width:auto;padding:0;background:#fff}
  h1{font-size:23pt}
  h2{margin-top:14pt;break-after:avoid;page-break-after:avoid}
  table{font-size:9pt}
  th,td{padding:5pt 6pt}
  .scorecard{grid-template-columns:130px 1fr;padding:10pt 12pt;gap:14pt;margin-bottom:12pt}
  .score-number{font-size:38pt}
  .card{break-inside:avoid;page-break-inside:avoid;margin-bottom:8pt;padding:9pt 11pt}
  .note{break-inside:avoid;page-break-inside:avoid;margin-top:12pt}
  footer{break-inside:avoid}
}
"""


def render_html(summary: dict) -> str:
    """Self-contained, print-ready executive report (no external assets)."""
    readiness = summary["readiness"]
    counts = readiness["counts"]
    score = readiness["score"]
    score_text = f"{score}<small>/100</small>" if score is not None else "n/a"
    gauge = 0 if score is None else max(0, min(100, int(score)))
    company = escape(summary["company"])

    framework_rows = []
    for item in summary["frameworks"]:
        severity = item.get("severity", "None")
        severity_cell = (
            _badge(f"{severity} risk", _severity_class(severity))
            if severity != "None"
            else '<span class="dash">—</span>'
        )
        framework_rows.append(
            '<tr>'
            f'<th scope="row"><span class="fw">{escape(item["label"])}</span>'
            f'<span class="fw-name">{escape(item["name"])}</span></th>'
            f'<td>{_badge(item["status"], _status_class(item["status"]))}</td>'
            f'<td>{severity_cell}</td>'
            f'<td class="deadline">{escape(item["deadline"])}</td>'
            '</tr>'
        )

    evidence_cards = []
    for item in summary["frameworks"]:
        if item["status"] not in ("Fail", "Warning"):
            continue
        plan = item.get("remediationPlan") or {}
        fix = plan.get("exactFix") or {}
        quote = item.get("evidenceQuote") or ""
        sev = item.get("severity", "Medium")
        problem = plan.get("problem") or item.get("remediation") or ""
        impact = plan.get("consequences") or ""
        redline = fix.get("copyRedline") or ""

        quote_html = (
            f"<blockquote>&ldquo;{escape(quote)}&rdquo;</blockquote>"
            if quote
            else '<p class="empty">No verbatim policy passage was returned for this '
            'framework; the gap was graded from the scanned pages.</p>'
        )
        details = []
        if problem:
            details.append(f"<div><dt>Gap</dt><dd>{escape(problem)}</dd></div>")
        if impact:
            details.append(f"<div><dt>Buyer impact</dt><dd>{escape(impact)}</dd></div>")
        if redline:
            details.append(
                f"<div><dt>Ship this wording</dt><dd><code>{escape(redline)}</code></dd></div>"
            )
        evidence_cards.append(
            '<article class="card">'
            '<div class="card-head">'
            f'<h3>{escape(item["label"])}</h3>'
            f'<div>{_badge(item["status"], _status_class(item["status"]))} '
            f'{_badge(sev + " risk", _severity_class(sev))}</div>'
            '</div>'
            f'<p class="card-sub">{escape(item["name"])} · {escape(item["deadline"])}</p>'
            f'{quote_html}'
            f'<dl class="findings">{"".join(details)}</dl>'
            '</article>'
        )
    evidence_html = "".join(evidence_cards) or (
        '<p class="clean">No open gaps in the four frameworks reviewed. Keep the '
        "current disclosures and re-scan after any product or claim change.</p>"
    )

    roadmap_rows = []
    for row in build_roadmap(summary):
        severity = row.get("severity") or ""
        severity_cell = (
            _badge(f"{severity}", _severity_class(severity))
            if severity
            else '<span class="dash">—</span>'
        )
        roadmap_rows.append(
            '<tr>'
            f'<th scope="row">{escape(row["window"])}'
            f'<span class="fw-name">{escape(row["phase"])}</span></th>'
            f'<td>{escape(row["framework"])}</td>'
            f'<td>{severity_cell}</td>'
            f'<td>{escape(row["fix"])}</td>'
            f'<td>{escape(row["owner"])}</td>'
            f'<td>{escape(row["proof"])}</td>'
            '</tr>'
        )

    sources = ", ".join(
        source.get("url", "") for source in summary["sources"] if source.get("url")
    ) or summary["target"]

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{escape(summary['report'])} — {company}</title>
<style>{HTML_CSS}</style>
</head>
<body>
<div class="report">
  <header class="masthead">
    <div class="brand"><span class="mark">S</span><div><strong>Soteria</strong>
      <span>AI compliance assurance</span></div></div>
    <span class="stamp">Confidential · client delivery</span>
  </header>

  <section class="title-block">
    <p class="eyebrow">Executive audit report</p>
    <h1>{escape(summary['report'])} — {company}</h1>
    <dl class="meta">
      <div><dt>Target</dt><dd>{escape(summary['target'])}</dd></div>
      <div><dt>Generated</dt><dd>{escape(summary['generatedAt'])}</dd></div>
      <div><dt>Document scanned</dt><dd>{summary['documentChars']:,} characters</dd></div>
      <div><dt>Frameworks</dt><dd>CA ADMT / CCPA · CO SB 26-189 · NYC LL 144 · TX TRAIGA</dd></div>
      <div><dt>Engine</dt><dd>{escape(summary['engine']['model'])}</dd></div>
      <div><dt>Sources</dt><dd>{escape(sources)}</dd></div>
    </dl>
  </section>

  <section class="scorecard" aria-label="Readiness scorecard">
    <div>
      <div class="score-number">{score_text}</div>
      <p class="score-label">Readiness score</p>
    </div>
    <div>
      <p class="verdict">{escape(readiness['verdict'])}</p>
      <p class="tally">{counts['fail']} failing · {counts['warning']} warning(s) · {counts['pass']} passing · {counts['outOfScope']} out of scope</p>
      <div class="gauge" role="img" aria-label="Readiness {gauge} of 100">
        <span style="width:{gauge}%"></span></div>
    </div>
  </section>

  <h2>Framework scorecard</h2>
  <table>
    <thead><tr><th scope="col">Framework</th><th scope="col">Status</th>
      <th scope="col">Severity</th><th scope="col">Deadline</th></tr></thead>
    <tbody>{''.join(framework_rows)}</tbody>
  </table>

  <h2>Gaps and policy evidence</h2>
  {evidence_html}

  <h2>30-day remediation roadmap</h2>
  <table>
    <thead><tr><th scope="col">Window</th><th scope="col">Framework</th>
      <th scope="col">Severity</th><th scope="col">Fix to ship</th>
      <th scope="col">Owner</th><th scope="col">Day 30 proof</th></tr></thead>
    <tbody>{''.join(roadmap_rows)}</tbody>
  </table>

  <section class="note">
    <p><strong>Scope and limits.</strong> {escape(summary['note'])}</p>
    <p>Grading is based on the text this scan could read at {escape(summary['target'])}.
      A policy behind a login, a PDF or a JavaScript-only page may not have been seen.</p>
  </section>

  <footer>
    <span>Soteria — AI compliance assurance</span>
    <span>Prepared {escape(summary['generatedAt'][:10])} · not formal legal advice</span>
  </footer>
</div>
</body>
</html>
"""


def try_render_pdf(html_text: str, path: Path) -> Path | None:
    """Write a PDF when a lightweight engine is importable, else return None.

    WeasyPrint is optional: it needs native GTK libraries, so a missing or
    broken install must never fail a delivery run. The HTML already carries
    print CSS, which is the documented fallback.
    """
    try:
        from weasyprint import HTML  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - absent or unloadable native dependency
        return None
    try:
        HTML(string=html_text, base_url=str(path.parent)).write_pdf(str(path))
    except Exception:  # noqa: BLE001 - a broken engine falls back to print CSS
        return None
    return path if path.exists() else None


def write_summary(
    summary: dict, out_dir: str | Path, *, want_pdf: bool = True
) -> tuple[Path, Path, Path, Path | None]:
    """Write Markdown, JSON, HTML, and a PDF when an engine is available."""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(summary["generatedAt"]).strftime("%Y%m%d-%H%M%S")
    stem = f"audit_{_slug(summary['company'])}_{stamp}"

    markdown_path = directory / f"{stem}.md"
    json_path = directory / f"{stem}.json"
    html_path = directory / f"{stem}.html"
    markdown_path.write_text(render_markdown(summary), encoding="utf-8")
    json_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    html_text = render_html(summary)
    html_path.write_text(html_text, encoding="utf-8")
    pdf_path = try_render_pdf(html_text, directory / f"{stem}.pdf") if want_pdf else None
    return markdown_path, json_path, html_path, pdf_path


def write_teaser_pdf(summary: dict, out_dir: str | Path) -> Path | None:
    """Write the one-page executive teaser PDF, or ``None`` without an engine.

    The filename is the client slug plus ``_teaser_audit.pdf``, so the file that
    lands in ``output/`` can be attached without renaming it first.
    """
    report = teaser_report_from_summary(summary)
    try:
        pdf = render_teaser_pdf(
            report, summary.get("company") or "Client", summary.get("target") or ""
        )
    except RuntimeError:
        return None
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{_slug(summary.get('company') or 'client')}_teaser_audit.pdf"
    path.write_bytes(pdf)
    return path


def _sources(page: scraper.Page) -> list[dict]:
    return [{"kind": section.kind, "url": section.url} for section in page.sections]


# --------------------------------------------------------------------------- #
# Batch prospecting: CSV in, PDFs and an outreach-ready CSV out
# --------------------------------------------------------------------------- #


class _StageError(Exception):
    """One prospect failed at ``stage``; the batch records it and carries on."""

    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message


def _clean(value: object) -> str:
    return " ".join(str(value or "").split())


def load_prospects(path: str | Path) -> list[dict[str, str]]:
    """Read ``prospects.csv`` into normalised rows, skipping blank lines.

    A UTF-8 BOM (what Excel writes) is tolerated. The five documented columns
    must be present; blank cells are allowed and handled per row, so a prospect
    without a privacy URL still gets audited from its website.
    """
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(f"Prospect CSV not found: {source}")

    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        reader.fieldnames = [_clean(name) for name in (reader.fieldnames or [])]
        missing = [
            column for column in BATCH_COLUMNS if column not in (reader.fieldnames or [])
        ]
        if missing:
            raise ValueError(
                f"{source} is missing column(s): {', '.join(missing)}. "
                f"Expected: {', '.join(BATCH_COLUMNS)}"
            )

        rows: list[dict[str, str]] = []
        for line_number, raw in enumerate(reader, start=2):
            row = {column: _clean(raw.get(column)) for column in BATCH_COLUMNS}
            if not any(row.values()):
                continue
            row["row"] = str(line_number)
            rows.append(row)
    return rows


def _unique_slug(company: str, used: set[str]) -> str:
    """Filesystem-safe company slug; repeats get ``-2``, ``-3``, ..."""
    base = _slug(company)
    slug = base
    suffix = 2
    while slug in used:
        tail = f"-{suffix}"
        slug = base[: 40 - len(tail)].rstrip("-") + tail
        suffix += 1
    used.add(slug)
    return slug


def _first_name(founder_name: str) -> str:
    tokens = _clean(founder_name).split()
    return tokens[0] if tokens else ""


def strip_email_links(text: str) -> str:
    """Remove URLs and the scanned-page list so the draft has no links."""
    lines = []
    for line in str(text or "").splitlines():
        if line.strip().lower().startswith("pages read:"):
            continue
        cleaned = _LINK_RE.sub("", line)
        cleaned = " ".join(cleaned.split())
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def build_outreach_email(
    teaser, *, company: str, founder_name: str, score: int | None
) -> tuple[str, str]:
    """Personalised subject and plain-text body from the shared teaser service.

    The body cites the one or two top missing disclosures the teaser already
    selected and stays link-free: no attachments, no URLs, no tracking.
    """
    gaps = list(teaser.top_gaps)[:EMAIL_MAX_GAPS]
    if gaps:
        noun = "gap" if len(gaps) == 1 else "gaps"
        subject = f"{company}: {len(gaps)} AI disclosure {noun} a buyer will flag"
    elif score is not None:
        subject = f"{company}: a quick read on your AI disclosure readiness"
    else:
        subject = f"{company}: a quick read on your AI disclosures"

    name = _first_name(founder_name)
    greeting = f"Hi {name}," if name else "Hi,"
    body = "\n".join(
        [
            greeting,
            "",
            strip_email_links(teaser.cold_outreach),
            "",
            "Best,",
            "The Soteria team",
        ]
    )
    return subject, body


def write_prospect_pdf(
    summary: dict, path: Path, *, want_pdf: bool = True
) -> Path | None:
    """Write the branded PDF, falling back to the print-ready HTML.

    A missing or broken PDF engine must never drop a prospect from the batch;
    the caller logs the fallback to ``batch_errors.csv``.
    """
    html_text = render_html(summary)
    path.parent.mkdir(parents=True, exist_ok=True)
    if want_pdf:
        rendered = try_render_pdf(html_text, path)
        if rendered is not None:
            return rendered
    path.with_suffix(".html").write_text(html_text, encoding="utf-8")
    return None


def _error_row(row: dict[str, str], stage: str, message: str) -> dict[str, str]:
    return {
        "company_name": row.get("company_name", ""),
        "website_url": row.get("website_url") or row.get("privacy_policy_url", ""),
        "stage": stage,
        "error": _clean(message),
    }


def _process_prospect(
    row: dict[str, str],
    *,
    slug: str,
    directory: Path,
    timeout: float,
    max_chars: int,
    want_pdf: bool,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Audit one prospect and return its outreach row plus non-fatal warnings."""
    company = row["company_name"]
    target_raw = row.get("privacy_policy_url") or row.get("website_url", "")

    try:
        target = validate_target(target_raw)
    except fetcher.FetchError as exc:
        raise _StageError("target", f"{exc.code}: {exc.message}") from exc

    try:
        page = scraper.scrape(target, timeout=timeout, max_chars=max_chars)
    except Exception as exc:  # noqa: BLE001 - one bad site must not stop the batch
        raise _StageError("fetch", f"{type(exc).__name__}: {exc}") from exc
    if len(page.text) < MIN_PROSPECT_CHARS:
        raise _StageError(
            "fetch",
            f"Not enough readable text to audit ({len(page.text)} characters).",
        )

    try:
        findings = auditor.audit_document(page.text, source=target)
    except Exception as exc:  # noqa: BLE001 - surface it in the error CSV
        raise _StageError("audit", f"{type(exc).__name__}: {exc}") from exc

    summary = build_summary(
        company=company,
        target=target,
        sources=_sources(page),
        document_chars=len(page.text),
        findings=findings,
    )

    warnings: list[dict[str, str]] = []
    report_error = ""
    try:
        pdf_path = write_prospect_pdf(
            summary, directory / "reports" / f"{slug}_audit.pdf", want_pdf=want_pdf
        )
    except Exception as exc:  # noqa: BLE001 - the audit itself is still good
        pdf_path = None
        report_error = f"{type(exc).__name__}: {exc}"
        warnings.append(_error_row(row, "report", report_error))
    if pdf_path is None and not report_error:
        warnings.append(
            _error_row(
                row,
                "pdf",
                "No PDF engine available; wrote the print-ready HTML instead.",
            )
        )

    try:
        teaser = teaser_report_from_summary(summary, max_gaps=EMAIL_MAX_GAPS)
        subject, body = build_outreach_email(
            teaser,
            company=company,
            founder_name=row.get("founder_name", ""),
            score=summary["readiness"]["score"],
        )
    except Exception as exc:  # noqa: BLE001 - no email means no outreach row
        raise _StageError("email", f"{type(exc).__name__}: {exc}") from exc

    score = summary["readiness"]["score"]
    return (
        {
            **{column: row.get(column, "") for column in BATCH_COLUMNS},
            "readiness_score": "" if score is None else str(score),
            "readiness_verdict": summary["readiness"]["verdict"],
            "top_gaps": "; ".join(
                f"{gap.label} ({gap.severity}): {gap.missing_disclosure}"
                for gap in teaser.top_gaps
            ),
            "pdf_path": str(pdf_path) if pdf_path else "",
            "email_subject": subject,
            "email_body": body,
        },
        warnings,
    )


def run_batch(
    rows: list[dict[str, str]],
    *,
    out_dir: str | Path = "output",
    timeout: float = DEFAULT_BATCH_TIMEOUT,
    max_chars: int = scraper.DEFAULT_MAX_CHARS,
    want_pdf: bool = True,
    progress=None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Audit every row; return ``(ready_rows, error_rows)`` and never raise."""
    directory = Path(out_dir)
    (directory / "reports").mkdir(parents=True, exist_ok=True)
    report = progress or (lambda message: None)

    ready: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    used_slugs: set[str] = set()

    for index, row in enumerate(rows, start=1):
        company = row.get("company_name", "").strip()
        if not company:
            errors.append(_error_row(row, "input", "company_name is empty."))
            continue
        if not (row.get("website_url") or row.get("privacy_policy_url")):
            errors.append(
                _error_row(
                    row, "input", "both website_url and privacy_policy_url are empty."
                )
            )
            continue

        slug = _unique_slug(company, used_slugs)
        report(f"[batch] {index}/{len(rows)} {company}")
        try:
            record, warnings = _process_prospect(
                row,
                slug=slug,
                directory=directory,
                timeout=timeout,
                max_chars=max_chars,
                want_pdf=want_pdf,
            )
        except _StageError as exc:
            errors.append(_error_row(row, exc.stage, exc.message))
            report(f"[batch]   failed at {exc.stage}: {exc.message}")
            continue
        except Exception as exc:  # noqa: BLE001 - never crash the batch
            errors.append(
                _error_row(row, "unexpected", f"{type(exc).__name__}: {exc}")
            )
            report(f"[batch]   failed: {type(exc).__name__}: {exc}")
            continue

        errors.extend(warnings)
        ready.append(record)
        score = record["readiness_score"] or "n/a"
        report(f"[batch]   readiness {score} — {record['readiness_verdict']}")

    return ready, errors


def write_batch_outputs(
    out_dir: str | Path,
    ready: list[dict[str, str]],
    errors: list[dict[str, str]],
) -> tuple[Path, Path]:
    """Write ``outreach_ready.csv`` and ``batch_errors.csv`` side by side."""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    ready_path = directory / "outreach_ready.csv"
    errors_path = directory / "batch_errors.csv"

    for path, columns, records in (
        (ready_path, OUTREACH_COLUMNS, ready),
        (errors_path, ERROR_COLUMNS, errors),
    ):
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(records)
    return ready_path, errors_path


def run_batch_mode(args: argparse.Namespace) -> int:
    """``--batch`` entry point: load, audit, export, report."""
    source = Path(args.batch)
    try:
        rows = load_prospects(source)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Batch input rejected: {exc}", file=sys.stderr)
        return 2
    if not rows:
        print(f"No prospect rows found in {source}.", file=sys.stderr)
        return 1

    print(f"[batch] {len(rows)} prospect(s) from {source}", flush=True)
    ready, errors = run_batch(
        rows,
        out_dir=args.out_dir,
        timeout=args.timeout,
        max_chars=args.max_chars,
        progress=lambda message: print(message, flush=True),
    )
    ready_path, errors_path = write_batch_outputs(args.out_dir, ready, errors)

    print(
        f"[batch] ready={len(ready)} error(s)={len(errors)} — ",
        end="",
        flush=True,
    )
    print(f"wrote {ready_path} and {errors_path}", flush=True)
    return 0 if ready else 1


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)
    if args.batch is not None:
        if not os.getenv("GROQ_API_KEY"):
            print("GROQ_API_KEY is missing. Add it to .env and retry.", file=sys.stderr)
            return 2
        return run_batch_mode(args)

    url = args.url_option or args.target
    # In teaser mode stdout is the deliverable, so progress stays on stderr and
    # the paste-ready text is the only thing in the pipe.
    status = sys.stderr if args.teaser else sys.stdout

    if not url:
        print("Provide a target URL, e.g. `python audit_cli.py https://acme.com`.", file=sys.stderr)
        return 2
    if not os.getenv("GROQ_API_KEY"):
        print("GROQ_API_KEY is missing. Add it to .env and retry.", file=sys.stderr)
        return 2

    try:
        target = validate_target(url)
    except fetcher.FetchError as exc:
        print(f"Rejected target: {exc}", file=sys.stderr)
        return 2

    print(f"[audit] scanning {target}", file=status)
    try:
        page = scraper.scrape(target, max_chars=args.max_chars)
    except Exception as exc:  # noqa: BLE001 - surface network/parse problems cleanly
        print(f"Could not scan the target: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if len(page.text) < 100:
        print(f"Not enough readable text to audit ({len(page.text)} characters).", file=sys.stderr)
        return 1

    print(f"[audit] grading {len(page.text):,} characters with {auditor.MODEL}", file=status)
    try:
        findings = auditor.audit_document(page.text, source=target)
    except Exception as exc:  # noqa: BLE001 - one failed call should not traceback
        print(f"Audit failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    summary = build_summary(
        company=args.company or company_from_url(target),
        target=target,
        sources=_sources(page),
        document_chars=len(page.text),
        findings=findings,
    )
    if args.teaser_pdf:
        teaser_pdf_path = write_teaser_pdf(summary, args.out_dir)
        if teaser_pdf_path:
            print(f"[audit] wrote {teaser_pdf_path}", file=status)
        else:
            print(
                "[audit] no PDF engine installed — teaser PDF skipped",
                file=sys.stderr,
            )

    if args.teaser:
        print(build_teaser(summary))
        return 0

    markdown_path, json_path, html_path, pdf_path = write_summary(summary, args.out_dir)

    readiness = summary["readiness"]
    score = f"{readiness['score']}/100" if readiness["score"] is not None else "n/a"
    print(f"[audit] readiness {score} — {readiness['verdict']}")
    for item in summary["frameworks"]:
        print(f"[audit] {item['label']}: {item['status']} ({item['severity']})")
    print(f"[audit] wrote {markdown_path}")
    print(f"[audit] wrote {json_path}")
    print(f"[audit] wrote {html_path}")
    if pdf_path:
        print(f"[audit] wrote {pdf_path}")
    else:
        print(
            "[audit] no PDF engine installed — open the HTML and print to PDF "
            "(Ctrl/Cmd+P) for a print-ready A4 report"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
