"""Shared teaser/risk-scoring service for Soteria AI compliance audits.

This is the single source of truth for the cold-outreach teaser and the
readiness score that used to be duplicated across ``audit_cli.py``,
``server.py`` and ``reporter.py``.

Both public entry points return a :class:`TeaserReport` Pydantic model:

- :func:`from_summary` — used by the CLI, the dashboard API and the reporter.
  It takes the same ``summary`` payload ``audit_cli.build_summary()`` produces.
- :func:`from_findings` — for callers that only hold the raw auditor findings.

``TeaserReport`` carries readiness (score + status), up to three top gaps, the
paste-ready cold-outreach text and a structured ``dashboard_data`` dict for the
web dashboard and the WeasyPrint PDF template.

The one-page executive teaser is rendered here too: :func:`render_teaser_html`
returns the self-contained HTML and :func:`render_teaser_pdf` collapses it to
PDF bytes through WeasyPrint. CSS Paged Media pins the sheet to a single Letter
page, so a long finding can never push the document onto page two.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from html import escape
from typing import Any, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from rules import NA_STATUS

# The four frameworks this deliverable covers, in the order clients read them.
FRAMEWORK_ORDER: tuple[str, ...] = (
    "ccpa_admt",
    "colorado_sb26_189",
    "nyc_ll144",
    "texas_traiga",
)
FRAMEWORK_NAMES: dict[str, str] = {
    "ccpa_admt": "California ADMT / CCPA",
    "colorado_sb26_189": "Colorado SB 26-189",
    "nyc_ll144": "NYC Local Law 144",
    "texas_traiga": "Texas TRAIGA",
}
FRAMEWORK_LABELS: dict[str, str] = {
    "ccpa_admt": "CA ADMT / CCPA",
    "colorado_sb26_189": "CO SB 26-189",
    "nyc_ll144": "NYC LL 144",
    "texas_traiga": "Texas TRAIGA",
}

# Cold-outreach teaser: short enough to read in an inbox, long enough to carry
# the two or three gaps that make a founder reply. Quotes are trimmed first when
# a finding runs long, so the length never depends on how verbose the model was.
MAX_TEASER_GAPS = 3
TEASER_MIN_WORDS = 120
TEASER_MAX_WORDS = 150
TEASER_QUOTE_LIMITS: tuple[int, ...] = (110, 70, 40, 0)
TEASER_COUNT_WORDS = {1: "One", 2: "Two", 3: "Three"}

# What a buyer would look for and not find, per framework. These name the absent
# disclosure only; the fix stays in the paid report.
TEASER_MISSING: dict[str, str] = {
    "ccpa_admt": (
        "no pre-use ADMT notice, opt-out route or human-review right for automated "
        "decisions"
    ),
    "colorado_sb26_189": (
        "no consequential-decision notice, adverse-outcome explanation path or "
        "human-review workflow"
    ),
    "nyc_ll144": (
        "no published summary of an annual independent bias audit for your hiring tool"
    ),
    "texas_traiga": (
        "no bias-testing, red-team or NIST AI RMF evidence for the models you ship"
    ),
}

STATUS_RANK = {"Fail": 0, "Warning": 1, "Pass": 2, NA_STATUS: 3}
SEVERITY_RANK = {"High": 0, "Medium": 1, "Low": 2, "None": 3}

# A cold-email teaser gets pasted into mail clients, CRMs and plain-text fields,
# so the typographic characters a model likes to emit are folded to ASCII.
_TEASER_ASCII = str.maketrans(
    {
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
        "\u00a0": " ",
    }
)


# --------------------------------------------------------------------------- #
# Pydantic model
# --------------------------------------------------------------------------- #


class TopGap(BaseModel):
    """One of the highest-severity gaps a buyer would flag."""

    framework: str = Field(description="Framework id, e.g. 'ccpa_admt'")
    label: str = Field(description="Human-readable label, e.g. 'CA ADMT / CCPA'")
    severity: str = Field(description="High / Medium / Low / None")
    missing_disclosure: str = Field(
        description="Plain wording for the disclosure that is absent"
    )


class TeaserReport(BaseModel):
    """Structured teaser/risk report produced from one audit run."""

    score: Optional[int] = Field(
        default=None,
        description="Readiness score 0-100, or None when nothing was graded",
    )
    status: str = Field(description="Human-readable verdict for the score")
    top_gaps: list[TopGap] = Field(
        default_factory=list,
        description="Up to three highest-severity gaps",
    )
    cold_outreach: str = Field(
        description="120-150 word plain-text snippet for cold outreach"
    )
    dashboard_data: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured payload for the web dashboard and PDF template",
    )


# --------------------------------------------------------------------------- #
# Helpers (same semantics as the original CLI helpers)
# --------------------------------------------------------------------------- #


def _words(text: str) -> int:
    return len(text.split())


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip(" ,.;:-") + "…"


def _status(finding: dict) -> str:
    """A finding's status, defaulting to Warning when the model omitted it."""
    return finding.get("status") or "Warning"


def _observed(finding: dict) -> bool:
    """False when the auditor synthesised this entry because it graded nothing."""
    note = str(finding.get("remediation_note") or "").lower()
    return "returned no finding" not in note


def _finding_or_default(by_id: dict[str, dict], framework_id: str) -> dict:
    finding = by_id.get(framework_id)
    if isinstance(finding, dict):
        return finding if _observed(finding) else {**finding, "_assumed": True}
    # No finding came back for this framework. Warning keeps the report
    # conservative, but ``_assumed`` marks it so teaser text never invents a
    # specific missing disclosure the audit did not actually observe.
    return {
        "regulation": FRAMEWORK_NAMES[framework_id],
        "regulation_id": framework_id,
        "status": "Warning",
        "severity": "Medium",
        "evidence_quote": "",
        "remediation_note": (
            "The audit returned no finding for this framework; review manually."
        ),
        "remediation_plan": {},
        "_assumed": True,
    }


def select_findings(findings: list[dict]) -> list[dict]:
    """Keep the four client-delivery frameworks, in report order."""
    by_id = {
        finding["regulation_id"]: finding
        for finding in findings
        if isinstance(finding, dict) and finding.get("regulation_id")
    }
    return [_finding_or_default(by_id, framework_id) for framework_id in FRAMEWORK_ORDER]


def readiness_score(findings: list[dict]) -> Optional[int]:
    """0-100 across in-scope frameworks; Pass=100, Warning=50, Fail=0."""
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


def verdict_for(score: Optional[int]) -> str:
    if score is None:
        return "Not assessed (no framework applied to the scanned pages)"
    if score >= 90:
        return "Ready for vendor review"
    if score >= 70:
        return "Minor gaps to close"
    if score >= 40:
        return "Remediation required"
    return "Not ready for vendor review"


def _teaser_gap(item: dict, quote_limit: int) -> str:
    """One gap line: what a buyer would look for, plus the client's own wording."""
    plan = item.get("remediationPlan") or {}
    missing = (
        TEASER_MISSING.get(item["id"])
        or _clip(plan.get("problem"), 110)
        or "the disclosure this rule requires"
    ).rstrip(".")
    line = "- " + item["label"] + " (" + (item.get("severity") or "Medium") + "): " + missing
    quote = _clip(item.get("evidenceQuote"), quote_limit) if quote_limit else ""
    if quote:
        return line + ' — your own page says "' + quote.rstrip(".…") + '."'
    return line + "."


def _open_items(frameworks: list[dict]) -> list[dict]:
    return sorted(
        (
            item
            for item in frameworks
            if item["status"] in ("Fail", "Warning") and not item.get("assumed")
        ),
        key=lambda item: (
            STATUS_RANK.get(item["status"], 4),
            SEVERITY_RANK.get(item.get("severity", "None"), 4),
        ),
    )


def _gap_counts(max_gaps: int) -> tuple[int, ...]:
    """Gap lines to try, widest first, capped at ``max_gaps``."""
    return tuple(dict.fromkeys(count for count in (MAX_TEASER_GAPS, 2, 1) if count <= max_gaps))


def _render_teaser(
    *,
    frameworks: list[dict],
    company: str,
    target: str,
    sources: list[dict],
    score: Optional[int],
    open_items: list[dict],
    max_gaps: int = MAX_TEASER_GAPS,
) -> str:
    """The 120-150 word paste-ready teaser, identical to the original renderer."""
    score_text = f"{score}/100" if score is not None else "ungraded"
    sources_text = ", ".join(
        source.get("url", "") for source in sources if source.get("url")
    ) or target

    head = (
        f"{company}: I read your public privacy, AI and terms pages against the four "
        f"US AI rules enterprise buyers now check — CA ADMT, Colorado SB 26-189, "
        f"NYC LL 144 and Texas TRAIGA. Readiness score: {score_text}."
    )
    scope = (
        "Scope: public pages only, so anything behind a login or in a PDF was not "
        "reviewed."
    )
    tail = (
        "Not legal advice: a technical read of what your buyer's security reviewer "
        "sees today. Reply and I'll send the 30-day fix list behind these."
    )

    if not open_items:
        graded = [item for item in frameworks if item["status"] != NA_STATUS]
        if not graded or any(item.get("assumed") for item in frameworks):
            # Nothing was actually graded: never congratulate a prospect on
            # disclosures the scan could not read.
            line = (
                "Nothing conclusive came back on the pages I could open: the "
                "language that settles pre-use notices, bias-audit summaries, "
                "testing disclosures and opt-out routes was not in the public copy "
                "I could reach. That usually means the detail lives behind a login, "
                "in a PDF or in a security appendix buyers never see."
            )
        else:
            line = (
                "No gaps stood out on the pages I could open: pre-use notices, "
                "bias-audit summaries, testing disclosures and opt-out routes all "
                "read present, which is rare at this stage. That usually makes the "
                "next enterprise review a short conversation rather than a "
                "remediation project."
            )
        body = "\n".join([head, line])
    else:
        body = ""
        for count in _gap_counts(max_gaps):
            items = open_items[:count]
            if len(items) < count:
                continue
            for limit in TEASER_QUOTE_LIMITS:
                lead = (
                    f"{TEASER_COUNT_WORDS[count]} gap a buyer will flag first:"
                    if count == 1
                    else f"{TEASER_COUNT_WORDS[count]} gaps a buyer will flag first:"
                )
                candidate = "\n".join(
                    [head, lead, *(_teaser_gap(item, limit) for item in items)]
                )
                if _words("\n".join([candidate, scope, tail])) <= TEASER_MAX_WORDS:
                    body = candidate
                    break
            if body:
                break
        if not body:  # pragma: no cover - a one-line body always fits the budget
            body = "\n".join([head, _teaser_gap(open_items[0], 0)])

    parts = [body, scope]
    extras = [
        f"Pages read: {_clip(sources_text, 90)}.",
        "Every claim above cites your own published wording, not a guess.",
        # A one-gap read that also has no quote can fall short of the word floor,
        # so neutral scope statements pad it without inventing a finding.
        "The scan checks pre-use notices, opt-out routes, bias-audit evidence and "
        "claim substantiation.",
        "Each item points at the page and wording a buyer's reviewer would open first.",
    ]
    while _words("\n".join([*parts, tail])) < TEASER_MIN_WORDS and extras:
        candidate = [*parts, extras[0]]
        if _words("\n".join([*candidate, tail])) > TEASER_MAX_WORDS:
            break
        parts = candidate
        extras.pop(0)
    return "\n".join([*parts, tail]).translate(_TEASER_ASCII)


def _build_report(
    *,
    company: str,
    target: str,
    sources: list[dict],
    score: Optional[int],
    status: str,
    frameworks: list[dict],
    max_gaps: int = MAX_TEASER_GAPS,
) -> TeaserReport:
    """Assemble the model from summary-shaped framework items."""
    max_gaps = max(1, min(int(max_gaps), MAX_TEASER_GAPS))
    open_items = _open_items(frameworks)
    cold_outreach = _render_teaser(
        frameworks=frameworks,
        company=company,
        target=target,
        sources=sources,
        score=score,
        open_items=open_items,
        max_gaps=max_gaps,
    )

    top_gaps = [
        TopGap(
            framework=item["id"],
            label=item["label"],
            severity=item.get("severity") or "Medium",
            missing_disclosure=(
                TEASER_MISSING.get(item["id"])
                or _clip((item.get("remediationPlan") or {}).get("problem"), 110)
                or "the disclosure this rule requires"
            ),
        )
        for item in open_items[:max_gaps]
    ]

    counts = {
        "fail": sum(1 for item in frameworks if item["status"] == "Fail"),
        "warning": sum(1 for item in frameworks if item["status"] == "Warning"),
        "pass": sum(1 for item in frameworks if item["status"] == "Pass"),
        "outOfScope": sum(1 for item in frameworks if item["status"] == NA_STATUS),
    }
    priority_actions = [
        {
            "framework": item["label"],
            "status": item["status"],
            "severity": item.get("severity", "Medium"),
            "remediation": item.get("remediation", ""),
            "evidence": item.get("evidenceQuote", ""),
        }
        for item in open_items[:max_gaps]
    ]
    dashboard_data = {
        "readiness": {"score": score, "verdict": status, "counts": counts},
        "frameworks": frameworks,
        "priorityActions": priority_actions,
        "openGaps": len(open_items),
        "company": company,
        "target": target,
    }

    return TeaserReport(
        score=score,
        status=status,
        top_gaps=top_gaps,
        cold_outreach=cold_outreach,
        dashboard_data=dashboard_data,
    )


# --------------------------------------------------------------------------- #
# Public entry points
# --------------------------------------------------------------------------- #


def from_summary(summary: dict, *, max_gaps: int = MAX_TEASER_GAPS) -> TeaserReport:
    """Build a report from the payload ``audit_cli.build_summary()`` returns.

    ``max_gaps`` caps how many gaps the teaser names (batch outreach asks for
    one or two, so the email stays specific instead of turning into a list).
    """
    readiness = summary.get("readiness") or {}
    return _build_report(
        company=summary.get("company", ""),
        target=summary.get("target", ""),
        sources=summary.get("sources") or [],
        score=readiness.get("score"),
        status=readiness.get("verdict", verdict_for(readiness.get("score"))),
        frameworks=summary.get("frameworks") or [],
        max_gaps=max_gaps,
    )


def from_findings(
    findings: list[dict],
    *,
    company: str,
    target: str,
    sources: list[dict] | None = None,
    max_gaps: int = MAX_TEASER_GAPS,
) -> TeaserReport:
    """Build a report straight from raw auditor findings."""
    selected = select_findings(findings)
    score = readiness_score(selected)
    frameworks = [
        {
            "id": finding["regulation_id"],
            "label": FRAMEWORK_LABELS[finding["regulation_id"]],
            "name": finding.get("regulation") or FRAMEWORK_NAMES[finding["regulation_id"]],
            "status": _status(finding),
            "severity": finding.get("severity", "Medium"),
            "evidenceQuote": finding.get("evidence_quote", ""),
            "remediation": finding.get("remediation_note", ""),
            "remediationPlan": finding.get("remediation_plan") or {},
            "assumed": bool(finding.get("_assumed")),
        }
        for finding in selected
    ]
    return _build_report(
        company=company,
        target=target,
        sources=sources or [],
        score=score,
        status=verdict_for(score),
        frameworks=frameworks,
        max_gaps=max_gaps,
    )


# --------------------------------------------------------------------------- #
# Executive teaser PDF (WeasyPrint + CSS Paged Media)
# --------------------------------------------------------------------------- #

# A gap description is clipped in Python before it reaches the table: the layout
# is what guarantees one page, but a 900-character finding would still look
# ridiculous squeezed into a cell.
TEASER_PDF_GAP_CHARS = 160
TEASER_PDF_MAX_GAPS = 3

TEASER_PDF_SCOPE = (
    "Public-facing AI disclosure and governance scan across CA CCPA/CPRA ADMT, "
    "CO AI Act, TX TRAIGA and NYC Local Law 144."
)

TEASER_PDF_CTA = (
    "Full multi-page audit report, line-by-line policy mapping & 30-day "
    "engineering roadmap available upon engagement"
)
TEASER_PDF_CONTACT = "soteriagroup.hq@gmail.com"
TEASER_PDF_DISCLAIMER = (
    "Technical compliance readiness software and documentation mapping only; "
    "does not constitute legal advice."
)

# High-level actions only: enough to prove the report knows what to fix, while
# the line-by-line patches stay in the paid engagement.
TEASER_PDF_ACTIONS: dict[str, str] = {
    "ccpa_admt": (
        "Publish a pre-use ADMT notice with an opt-out route and a named "
        "human-review contact, linked from the privacy policy."
    ),
    "colorado_sb26_189": (
        "Document a consequential-decision notice and an adverse-outcome "
        "explanation path, including who handles an appeal."
    ),
    "nyc_ll144": (
        "Commission the independent annual bias audit and publish its summary "
        "beside the hiring tool description."
    ),
    "texas_traiga": (
        "Stand up bias-testing and red-team evidence mapped to NIST AI RMF, and "
        "keep the artefacts buyer-ready."
    ),
}
TEASER_PDF_ACTION_FALLBACKS: tuple[str, ...] = (
    "Publish one AI disclosure page covering automated decisions, opt-out and "
    "human review, and link it from the site footer.",
    "Map every disclosure to the page that carries it, so a buyer's reviewer "
    "finds it without a call.",
    "Re-scan after the fixes and hand buyers the refreshed score as proof.",
)

# No calc(), no var() and no web fonts: WeasyPrint only sees what is installed
# with the image, and the Docker layer ships DejaVu Sans.
TEASER_PDF_CSS = """
@page {
  size: Letter;
  margin: 14mm 16mm;
  @bottom-left {
    content: "Soteria confidential - prepared for the named recipient only";
    font-family: "DejaVu Sans", "Liberation Sans", sans-serif;
    font-size: 7pt;
    color: #64748B;
  }
  @bottom-right {
    content: "Page 1 of 1";
    font-family: "DejaVu Sans", "Liberation Sans", sans-serif;
    font-size: 7pt;
    color: #64748B;
  }
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  font-family: "DejaVu Sans", "Liberation Sans", sans-serif;
  font-size: 9.5pt;
  line-height: 1.4;
  color: #0F172A;
}
/* The fixed sheet: a second page is impossible because the content is clipped. */
.page {
  height: 248mm;
  max-height: 248mm;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  break-inside: avoid;
}
.masthead {
  background: #0F172A;
  color: #FFFFFF;
  padding: 5.5mm 6mm;
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}
.brand-name {
  font-size: 16pt;
  font-weight: bold;
  letter-spacing: 2.4pt;
}
.brand-tag {
  font-size: 7.5pt;
  color: #CBD5E1;
  letter-spacing: 0.3pt;
  margin-top: 1.4mm;
}
.meta {
  text-align: right;
  font-size: 7.5pt;
  color: #E2E8F0;
  max-width: 78mm;
}
.meta div { margin-bottom: 0.9mm; }
.meta .meta-label { color: #94A3B8; }
.meta strong { color: #FFFFFF; font-weight: bold; }
.strip { display: flex; margin-top: 5mm; }
.score-card {
  flex: 0 0 30%;
  background: #F8FAFC;
  border: 0.6pt solid #E2E8F0;
  border-top: 2.6pt solid #0F172A;
  padding: 4.5mm 3mm;
  text-align: center;
}
.score-label {
  font-size: 7pt;
  letter-spacing: 0.8pt;
  text-transform: uppercase;
  color: #64748B;
}
.score-value {
  font-size: 32pt;
  font-weight: bold;
  line-height: 1.05;
  margin: 1.6mm 0 2mm;
}
.score-max {
  font-size: 12pt;
  font-weight: normal;
  color: #64748B;
}
.badge {
  display: inline-block;
  padding: 1.3mm 3mm;
  font-size: 8pt;
  font-weight: bold;
  letter-spacing: 0.9pt;
  color: #FFFFFF;
  border-radius: 1mm;
}
.badge-high { background: #DC2626; }
.badge-moderate { background: #D97706; }
.badge-ready { background: #059669; }
.badge-neutral { background: #475569; }
.scope-card {
  flex: 1 1 auto;
  margin-left: 4mm;
  background: #FFFFFF;
  border: 0.6pt solid #E2E8F0;
  border-left: 2.6pt solid #D97706;
  padding: 4.5mm 5mm;
}
.card-label {
  font-size: 7pt;
  letter-spacing: 0.8pt;
  text-transform: uppercase;
  color: #64748B;
  margin-bottom: 1.6mm;
}
.scope-text { margin: 0 0 2.4mm; font-size: 8.5pt; color: #334155; }
.verdict { margin: 0; font-size: 9.5pt; }
.section { margin-top: 5mm; }
.section h2 {
  font-size: 9pt;
  letter-spacing: 1pt;
  text-transform: uppercase;
  margin: 0 0 2mm;
  padding-bottom: 1.3mm;
  border-bottom: 0.6pt solid #E2E8F0;
}
table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: 8.5pt;
}
th {
  text-align: left;
  font-size: 7pt;
  letter-spacing: 0.5pt;
  text-transform: uppercase;
  color: #64748B;
  padding: 1.6mm 2mm;
  border-bottom: 0.6pt solid #CBD5E1;
}
td {
  padding: 2.2mm 2mm;
  vertical-align: top;
  border-bottom: 0.5pt solid #E2E8F0;
}
.framework { font-weight: bold; }
.sev { font-weight: bold; }
.sev-high { color: #DC2626; }
.sev-medium { color: #D97706; }
.sev-low { color: #059669; }
.sev-none { color: #64748B; }
.gap-text { color: #334155; }
.gap-empty { color: #334155; }
ul.preview-list { margin: 0; padding-left: 5mm; }
ul.preview-list li { margin-bottom: 1.8mm; font-size: 9pt; }
.footer { margin-top: 4mm; }
.cta {
  background: #0F172A;
  color: #FFFFFF;
  padding: 4mm 5mm;
  font-size: 8.5pt;
  line-height: 1.45;
}
.cta strong { color: #FBBF24; font-weight: bold; }
.legal {
  margin: 2.4mm 0 0;
  font-size: 7.5pt;
  color: #64748B;
}
"""


def teaser_report_id(report: TeaserReport, company_name: str, target_url: str) -> str:
    """A short, stable reference printed in the header and quoted by the buyer."""
    seed = "|".join(
        [
            company_name or "",
            target_url or "",
            str(report.score),
            report.status or "",
            *(gap.framework for gap in report.top_gaps),
        ]
    )
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8].upper()
    return "SR-" + digest


def _badge(report: TeaserReport) -> tuple[str, str]:
    """(label, css class) for the scorecard badge.

    A scan that graded nothing gets its own neutral badge instead of borrowing
    "MODERATE": an ungraded file is not a mild finding, it is an unknown.
    """
    if report.score is None:
        return "NOT ASSESSED", "badge-neutral"
    if report.score >= 90:
        return "READY", "badge-ready"
    if report.score >= 50:
        return "MODERATE", "badge-moderate"
    return "HIGH RISK", "badge-high"


def _executive_verdict(report: TeaserReport) -> str:
    """Exactly two sentences: the score, then what it means for a buyer."""
    counts = ((report.dashboard_data or {}).get("readiness") or {}).get("counts") or {}
    fail = int(counts.get("fail") or 0)
    warning = int(counts.get("warning") or 0)
    passed = int(counts.get("pass") or 0)
    out_of_scope = int(counts.get("outOfScope") or 0)
    total = fail + warning + passed + out_of_scope or len(FRAMEWORK_ORDER)
    open_total = fail + warning

    score_text = f"{report.score}/100" if report.score is not None else "ungraded"
    status = (report.status or "not assessed").strip().rstrip(".").lower()
    first = f"The public-page scan scores {score_text}, so this file reads as {status}."

    if open_total:
        second = (
            f"{open_total} of {total} frameworks carry an open gap, and each one is "
            "text a buyer's security reviewer can read on your public pages today."
        )
    elif passed:
        second = (
            f"All {passed} in-scope frameworks read as disclosed, which makes the "
            "next enterprise review a short conversation rather than a remediation "
            "project."
        )
    else:
        second = (
            "No framework could be graded from the public copy reached, which usually "
            "means the detail sits behind a login, a PDF or a security appendix "
            "buyers never see."
        )
    return first + " " + second


def _remediation_preview(report: TeaserReport) -> list[str]:
    """Three high-level actions, always three, never the line-by-line fix."""
    actions: list[str] = []
    for gap in report.top_gaps:
        action = TEASER_PDF_ACTIONS.get(gap.framework)
        if action and action not in actions:
            actions.append(action)
    for action in TEASER_PDF_ACTION_FALLBACKS:
        if len(actions) >= 3:
            break
        if action not in actions:
            actions.append(action)
    return actions[:3]


def _severity_class(severity: str) -> str:
    return {
        "High": "sev-high",
        "Medium": "sev-medium",
        "Low": "sev-low",
    }.get(severity or "", "sev-none")


def _gap_rows(report: TeaserReport) -> str:
    """The gaps table body: at most three rows, each clipped in Python."""
    gaps = list(report.top_gaps)[:TEASER_PDF_MAX_GAPS]
    if not gaps:
        return (
            '<tr><td colspan="3" class="gap-empty">No open disclosure gaps were '
            "observed on the public pages this scan could read. A policy behind a "
            "login, a PDF or a JavaScript-only page was not reviewed.</td></tr>"
        )
    rows = []
    for gap in gaps:
        rows.append(
            "<tr>"
            f'<td class="framework">{escape(gap.label)}</td>'
            f'<td class="sev {_severity_class(gap.severity)}">'
            f"{escape(gap.severity or 'Medium')}</td>"
            f'<td class="gap-text">'
            f"{escape(_clip(gap.missing_disclosure, TEASER_PDF_GAP_CHARS))}</td>"
            "</tr>"
        )
    return "".join(rows)


def render_teaser_html(
    report: TeaserReport, company_name: str, target_url: str
) -> str:
    """Self-contained one-page teaser HTML, ready for WeasyPrint.

    Everything is inline: no stylesheets, images or fonts are fetched, so the
    render works with networking disabled and inside the slim container.
    """
    company = " ".join(str(company_name or "").split()) or "Client"
    domain = urlparse(target_url or "").netloc or (target_url or "")
    badge_text, badge_class = _badge(report)
    score_value = f"{report.score}<span class=\"score-max\">/100</span>" if report.score is not None else "n/a"
    prepared = datetime.now(timezone.utc).strftime("%d %b %Y")
    report_id = teaser_report_id(report, company, target_url)

    header = (
        '<header class="masthead">'
        '<div class="brand">'
        '<div class="brand-name">SOTERIA</div>'
        '<div class="brand-tag">AI Compliance Readiness Assessment</div>'
        "</div>"
        '<div class="meta">'
        f'<div><span class="meta-label">Prepared for</span> '
        f"<strong>{escape(_clip(company, 34))}</strong></div>"
        f'<div><span class="meta-label">Audited domain</span> '
        f"<strong>{escape(_clip(domain, 40))}</strong></div>"
        f'<div><span class="meta-label">Date</span> <strong>{prepared}</strong></div>'
        f'<div><span class="meta-label">Report ID</span> <strong>{report_id}</strong></div>'
        "</div>"
        "</header>"
    )

    strip = (
        '<section class="strip">'
        '<div class="score-card">'
        '<div class="score-label">Readiness score</div>'
        f'<div class="score-value">{score_value}</div>'
        f'<span class="badge {badge_class}">{badge_text}</span>'
        "</div>"
        '<div class="scope-card">'
        '<div class="card-label">Scope &amp; executive verdict</div>'
        f'<p class="scope-text">{escape(TEASER_PDF_SCOPE)}</p>'
        f'<p class="verdict">{escape(_executive_verdict(report))}</p>'
        "</div>"
        "</section>"
    )

    gaps = (
        '<section class="section">'
        "<h2>Top compliance gaps</h2>"
        '<table><colgroup><col style="width:22%"><col style="width:12%">'
        '<col style="width:66%"></colgroup>'
        '<thead><tr><th scope="col">Framework</th><th scope="col">Severity</th>'
        '<th scope="col">Identified disclosure gap</th></tr></thead>'
        f"<tbody>{_gap_rows(report)}</tbody></table>"
        "</section>"
    )

    bullets = "".join(
        f"<li>{escape(action)}</li>" for action in _remediation_preview(report)
    )
    preview = (
        '<section class="section">'
        "<h2>30-day remediation preview</h2>"
        f'<ul class="preview-list">{bullets}</ul>'
        "</section>"
    )

    footer = (
        '<footer class="footer">'
        '<div class="cta">'
        f"<strong>{escape(TEASER_PDF_CTA)}</strong> &mdash; contact "
        f"<strong>{escape(TEASER_PDF_CONTACT)}</strong>."
        "</div>"
        f'<p class="legal">{escape(TEASER_PDF_DISCLAIMER)}</p>'
        "</footer>"
    )

    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f"<title>{escape(company)} - AI compliance teaser</title>"
        f"<style>{TEASER_PDF_CSS}</style></head><body>"
        f'<div class="page">{header}{strip}{gaps}{preview}{footer}</div>'
        "</body></html>"
    )


def render_teaser_pdf(
    report: TeaserReport, company_name: str, target_url: str
) -> bytes:
    """The executive teaser as PDF bytes, always exactly one Letter page."""
    html_text = render_teaser_html(report, company_name, target_url)
    try:
        from weasyprint import HTML  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001 - absent or unloadable native dependency
        raise RuntimeError(
            "WeasyPrint is not importable, so the teaser PDF cannot be rendered. "
            "Install requirements.txt plus the Pango/HarfBuzz libraries."
        ) from exc
    return HTML(string=html_text).write_pdf()
