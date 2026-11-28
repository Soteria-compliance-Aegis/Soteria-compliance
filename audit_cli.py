"""Client-delivery CLI: scan one public URL and export a one-page audit summary.

    python audit_cli.py https://acme.com
    python audit_cli.py --url https://acme.com/privacy --company "Acme, Inc."

The scanner probes the target's privacy, security/trust and AI/terms pages, then
grades the resulting document against the four frameworks a US buyer reviews:
California ADMT/CCPA, Colorado SB 26-189, NYC Local Law 144 and Texas TRAIGA.
Every run writes one Markdown page and one machine-readable JSON file, both
named after the client and the run time, ready to attach to an email.

Technical AI risk assessment, not legal advice.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

import auditor
import fetcher
import scraper
from diff_engine import FRAMEWORKS
from rules import NA_STATUS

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
STATUS_RANK = {"Fail": 0, "Warning": 1, "Pass": 2, NA_STATUS: 3}
SEVERITY_RANK = {"High": 0, "Medium": 1, "Low": 2, "None": 3}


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
        help="Directory for the Markdown and JSON exports (default: output)",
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


def _finding_or_default(by_id: dict[str, dict], framework_id: str) -> dict:
    finding = by_id.get(framework_id)
    if isinstance(finding, dict):
        return finding
    return {
        "regulation": FRAMEWORKS[framework_id]["name"],
        "regulation_id": framework_id,
        "status": "Warning",
        "severity": "Medium",
        "evidence_quote": "",
        "remediation_note": "The audit returned no finding for this framework; review manually.",
        "remediation_plan": {},
    }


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
    graded = [finding for finding in findings if finding.get("status") != NA_STATUS]
    if not graded:
        return None
    points = sum(
        100 if finding["status"] == "Pass" else 50 if finding["status"] == "Warning" else 0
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
        "fail": sum(1 for finding in selected if finding["status"] == "Fail"),
        "warning": sum(1 for finding in selected if finding["status"] == "Warning"),
        "pass": sum(1 for finding in selected if finding["status"] == "Pass"),
        "outOfScope": sum(1 for finding in selected if finding["status"] == NA_STATUS),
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
                "status": finding.get("status", "Warning"),
                "severity": finding.get("severity", "Medium"),
                "evidenceQuote": finding.get("evidence_quote", ""),
                "remediation": finding.get("remediation_note", ""),
                "remediationPlan": finding.get("remediation_plan") or {},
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


def write_summary(summary: dict, out_dir: str | Path) -> tuple[Path, Path]:
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromisoformat(summary["generatedAt"]).strftime("%Y%m%d-%H%M")
    stem = f"audit_{_slug(summary['company'])}_{stamp}"

    markdown_path = directory / f"{stem}.md"
    json_path = directory / f"{stem}.json"
    markdown_path.write_text(render_markdown(summary), encoding="utf-8")
    json_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return markdown_path, json_path


def _sources(page: scraper.Page) -> list[dict]:
    return [{"kind": section.kind, "url": section.url} for section in page.sections]


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)
    url = args.url_option or args.target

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

    print(f"[audit] scanning {target}")
    try:
        page = scraper.scrape(target, max_chars=args.max_chars)
    except Exception as exc:  # noqa: BLE001 - surface network/parse problems cleanly
        print(f"Could not scan the target: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if len(page.text) < 100:
        print(f"Not enough readable text to audit ({len(page.text)} characters).", file=sys.stderr)
        return 1

    print(f"[audit] grading {len(page.text):,} characters with {auditor.MODEL}")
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
    markdown_path, json_path = write_summary(summary, args.out_dir)

    readiness = summary["readiness"]
    score = f"{readiness['score']}/100" if readiness["score"] is not None else "n/a"
    print(f"[audit] readiness {score} — {readiness['verdict']}")
    for item in summary["frameworks"]:
        print(f"[audit] {item['label']}: {item['status']} ({item['severity']})")
    print(f"[audit] wrote {markdown_path}")
    print(f"[audit] wrote {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
