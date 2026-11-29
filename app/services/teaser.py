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
"""

from __future__ import annotations

from typing import Any, Optional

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
