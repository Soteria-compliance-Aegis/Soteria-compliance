"""The executive teaser PDF is a strict one-page deliverable.

WeasyPrint is optional at runtime but present in the Docker image and the
development venv, so these tests render for real rather than mocking the engine:
a mocked renderer could never catch a layout that spills onto page two.
"""

from __future__ import annotations

from weasyprint import HTML

from app.services.teaser import (
    TEASER_PDF_GAP_CHARS,
    TeaserReport,
    TopGap,
    render_teaser_html,
    render_teaser_pdf,
)

COMPANY = "Stripe, Inc."
TARGET = "https://stripe.com/privacy"

# Deliberately far longer than the table column can hold: Python clips it to
# TEASER_PDF_GAP_CHARS before layout, and the fixed sheet clips anything left.
LONG_GAP = (
    "no pre-use automated-decision notice, opt-out route, human-review right or "
    "published retention limit for the models that rank applicants, "
) * 5


def _report() -> TeaserReport:
    return TeaserReport(
        score=42,
        status="Remediation required",
        top_gaps=[
            TopGap(
                framework="ccpa_admt",
                label="CA ADMT / CCPA",
                severity="High",
                missing_disclosure=LONG_GAP,
            ),
            TopGap(
                framework="colorado_sb26_189",
                label="CO SB 26-189",
                severity="High",
                missing_disclosure=LONG_GAP,
            ),
            TopGap(
                framework="texas_traiga",
                label="Texas TRAIGA",
                severity="Medium",
                missing_disclosure=LONG_GAP,
            ),
        ],
        cold_outreach="",
        dashboard_data={
            "readiness": {
                "score": 42,
                "verdict": "Remediation required",
                "counts": {"fail": 1, "warning": 2, "pass": 1, "outOfScope": 0},
            },
            "company": COMPANY,
            "target": TARGET,
        },
    )


def test_render_teaser_pdf_returns_valid_pdf_bytes():
    pdf = render_teaser_pdf(_report(), COMPANY, TARGET)

    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 1000


def test_teaser_stays_on_one_page_with_three_maximum_length_gaps():
    assert len(LONG_GAP) > TEASER_PDF_GAP_CHARS
    html_text = render_teaser_html(_report(), COMPANY, TARGET)

    # The 160-character cap is applied in Python, before the table is laid out.
    assert html_text.count("\u2026") >= 3

    document = HTML(string=html_text).render()
    assert len(document.pages) == 1
