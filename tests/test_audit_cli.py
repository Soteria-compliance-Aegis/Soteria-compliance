"""Offline checks for the client-delivery audit CLI."""

from __future__ import annotations

import json
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import audit_cli
import auditor
import scraper
from rules import NA_STATUS

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)

FINDINGS = auditor.normalize_findings(
    [
        {
            "regulation": "ccpa_admt",
            "status": "Fail",
            "severity": "High",
            "evidence_quote": "We score applicants automatically.",
            "remediation_note": "Add a pre-use ADMT notice and an opt-out route.",
        },
        {
            "regulation": "colorado_sb26_189",
            "status": "Warning",
            "severity": "Medium",
            "evidence_quote": "",
            "remediation_note": "Publish adverse-outcome and human-review routes.",
        },
        {
            "regulation": "nyc_ll144",
            "status": NA_STATUS,
            "remediation_note": "No hiring or promotion AEDT is described.",
        },
        {
            "regulation": "texas_traiga",
            "status": "Pass",
            "severity": "Low",
            "evidence_quote": "Models are tested against NIST AI RMF.",
            "remediation_note": "Keep the testing summary current.",
        },
        {
            "regulation": "ftc_section5",
            "status": "Fail",
            "severity": "High",
            "evidence_quote": "100% unbiased.",
            "remediation_note": "Remove the absolute claim.",
        },
    ]
)


def _summary() -> dict:
    return audit_cli.build_summary(
        company="Acme",
        target="https://acme.com/privacy",
        sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
        document_chars=4_200,
        findings=FINDINGS,
        generated_at=NOW,
    )


def test_select_findings_keeps_only_the_four_client_frameworks():
    selected = audit_cli.select_findings(FINDINGS)
    assert [finding["regulation_id"] for finding in selected] == list(
        audit_cli.FRAMEWORK_ORDER
    )
    assert {"ftc_section5", "india_dpdp", "illinois_hb3773"}.isdisjoint(
        finding["regulation_id"] for finding in selected
    )


def test_readiness_score_ignores_out_of_scope_frameworks():
    summary = _summary()
    # Fail=0, Warning=50, Pass=100, N/A excluded -> 50.
    assert summary["readiness"]["score"] == 50
    assert summary["readiness"]["verdict"] == "Remediation required"
    assert summary["readiness"]["counts"] == {
        "fail": 1,
        "warning": 1,
        "pass": 1,
        "outOfScope": 1,
    }


def test_findings_without_a_status_are_graded_as_warnings():
    # The model can omit ``status``; a report must not raise on it and must not
    # silently score the framework as a pass.
    findings = [
        {"regulation_id": framework_id, "severity": "Medium"}
        for framework_id in audit_cli.FRAMEWORK_ORDER
    ]
    summary = audit_cli.build_summary(
        company="Acme",
        target="https://acme.com/privacy",
        sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
        document_chars=4_200,
        findings=findings,
        generated_at=NOW,
    )

    assert summary["readiness"]["counts"] == {
        "fail": 0,
        "warning": 4,
        "pass": 0,
        "outOfScope": 0,
    }
    assert summary["readiness"]["score"] == 50
    assert all(item["status"] == "Warning" for item in summary["frameworks"])


def test_outputs_from_the_same_minute_do_not_overwrite(tmp_path):
    def delivery(minute_offset: int):
        findings = auditor.normalize_findings([])
        return audit_cli.write_summary(
            audit_cli.build_summary(
                company="Acme",
                target="https://acme.com/privacy",
                sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
                document_chars=4_200,
                findings=findings,
                generated_at=NOW.replace(minute=NOW.minute + minute_offset),
            ),
            tmp_path,
            want_pdf=False,
        )

    first, second = delivery(0), delivery(1)

    assert first[0].stem != second[0].stem
    assert sorted(path.name for path in tmp_path.glob("audit_*.md")) == sorted(
        [first[0].name, second[0].name]
    )


def test_markdown_is_a_single_page_with_all_four_frameworks():
    markdown = audit_cli.render_markdown(_summary())
    for label in audit_cli.FRAMEWORK_LABELS.values():
        assert label in markdown
    assert "Readiness: 50/100" in markdown
    assert markdown.count("## Priority actions") == 1
    assert "> We score applicants automatically." in markdown
    # Only open gaps become actions; the pass and the N/A item stay in the table.
    assert "1. **CA ADMT / CCPA — Fail" in markdown
    assert "2. **CO SB 26-189 — Warning" in markdown
    assert "Texas TRAIGA — Pass" not in markdown
    assert len(markdown.splitlines()) < 45


def test_write_summary_emits_markdown_json_and_html(tmp_path):
    markdown_path, json_path, html_path, pdf_path = audit_cli.write_summary(
        _summary(), tmp_path
    )
    assert markdown_path.parent == json_path.parent == tmp_path
    assert html_path.parent == tmp_path
    assert markdown_path.suffix == ".md" and json_path.suffix == ".json"
    assert html_path.suffix == ".html"
    assert markdown_path.stem == json_path.stem == html_path.stem
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["report"] == audit_cli.REPORT_TITLE
    assert [item["id"] for item in payload["frameworks"]] == list(
        audit_cli.FRAMEWORK_ORDER
    )
    assert payload["priorityActions"][0]["framework"] == "CA ADMT / CCPA"
    assert "Operational readiness assessment" in markdown_path.read_text(encoding="utf-8")
    # The PDF is optional: either it was written, or the HTML print CSS carries it.
    assert pdf_path is None or (pdf_path.suffix == ".pdf" and pdf_path.exists())


def test_html_is_self_contained_and_print_ready(tmp_path):
    _, _, html_path, _ = audit_cli.write_summary(_summary(), tmp_path)
    page = html_path.read_text(encoding="utf-8")

    assert page.startswith("<!DOCTYPE html>")
    assert "<style>" in page and "</style>" in page
    assert "@media print" in page and "@page" in page and "A4" in page
    # No external stylesheet, script or image: the file must open offline.
    assert "<link" not in page
    assert "<script" not in page
    assert '<img' not in page

    assert "Soteria" in page
    assert "Executive audit report" in page
    assert "50<small>/100</small>" in page
    assert "Remediation required" in page
    assert "gauge" in page and 'style="width:50%"' in page
    assert "1 failing · 1 warning(s) · 1 passing · 1 out of scope" in page
    for label in audit_cli.FRAMEWORK_LABELS.values():
        assert label in page


def test_html_shows_severity_badges_and_policy_quotes():
    page = audit_cli.render_html(_summary())

    assert "sev-high" in page and ">High risk<" in page
    assert "sev-medium" in page and ">Medium risk<" in page
    assert "st-fail" in page and "st-pass" in page and "st-na" in page
    # The verbatim policy passage behind the CA ADMT gap is quoted, not summarised.
    assert "&ldquo;We score applicants automatically.&rdquo;" in page
    assert "Add a pre-use ADMT notice and an opt-out route." in page
    # A framework that returned no quote says so instead of inventing evidence.
    assert "No verbatim policy passage was returned" in page


def test_html_escapes_untrusted_client_text(tmp_path):
    findings = auditor.normalize_findings(
        [
            {
                "regulation": "ccpa_admt",
                "status": "Fail",
                "severity": "High",
                "evidence_quote": '<img src=x onerror="alert(1)">We score applicants.',
                "remediation_note": "Add a notice.",
            }
        ]
    )
    summary = audit_cli.build_summary(
        company='Acme <script>alert(1)</script>',
        target="https://acme.com/privacy?a=1&b=2",
        sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
        document_chars=1_000,
        findings=findings,
        generated_at=NOW,
    )
    page = audit_cli.render_html(summary)

    assert "<script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "<img src=x" not in page
    assert "&lt;img src=x" in page
    assert "a=1&amp;b=2" in page


def test_roadmap_is_a_dated_sprint_for_open_gaps_only():
    rows = audit_cli.build_roadmap(_summary())

    assert [row["window"] for row in rows] == [
        "Days 1–7",
        "Days 8–14",
        "Days 22–30",
    ]
    assert [row["phase"] for row in rows] == ["Contain", "Disclose", "Sign off"]
    # Failing first, then warning; the passing and out-of-scope items stay off
    # the client's paid sprint.
    assert [row["framework"] for row in rows[:2]] == [
        "CA ADMT / CCPA",
        "CO SB 26-189",
    ]
    assert all(row["fix"] and row["owner"] and row["proof"] for row in rows)
    assert "NYC LL 144" not in " ".join(row["framework"] for row in rows)
    assert rows[-1]["framework"] == "All four frameworks"

    page = audit_cli.render_html(_summary())
    assert "30-day remediation roadmap" in page
    assert "Days 22–30" in page and "Day 30 proof" in page


def test_html_without_grades_reports_not_assessed():
    findings = [
        {"regulation_id": framework_id, "status": NA_STATUS}
        for framework_id in audit_cli.FRAMEWORK_ORDER
    ]
    summary = audit_cli.build_summary(
        company="Acme",
        target="https://acme.com",
        sources=[],
        document_chars=0,
        findings=findings,
        generated_at=NOW,
    )
    page = audit_cli.render_html(summary)

    assert summary["readiness"]["score"] is None
    assert "Not assessed" in page
    assert "n/a" in page
    assert 'style="width:0%"' in page
    assert "No open gaps" in page
    assert len(audit_cli.build_roadmap(summary)) == 1


def test_pdf_is_written_when_weasyprint_is_importable(monkeypatch, tmp_path):
    written: dict = {}

    class FakeHTML:
        def __init__(self, *, string, base_url=""):
            written["html"] = string
            written["base_url"] = base_url

        def write_pdf(self, target):
            written["target"] = target
            Path(target).write_bytes(b"%PDF-1.7 fake")

    module = types.ModuleType("weasyprint")
    module.HTML = FakeHTML
    monkeypatch.setitem(sys.modules, "weasyprint", module)

    pdf_path = audit_cli.try_render_pdf("<html>report</html>", tmp_path / "audit.pdf")

    assert pdf_path == tmp_path / "audit.pdf"
    assert pdf_path.read_bytes().startswith(b"%PDF")
    assert written["html"] == "<html>report</html>"
    assert written["target"] == str(pdf_path)


def test_pdf_falls_back_to_print_css_without_an_engine(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "weasyprint", None)  # import raises ImportError
    target = tmp_path / "audit.pdf"

    assert audit_cli.try_render_pdf("<html>report</html>", target) is None
    assert not target.exists()

    _, _, html_path, pdf_path = audit_cli.write_summary(_summary(), tmp_path)
    assert html_path.exists()
    assert pdf_path is None
    assert "@media print" in html_path.read_text(encoding="utf-8")


def test_broken_pdf_engine_never_fails_a_delivery(monkeypatch, tmp_path):
    class BoomHTML:
        def __init__(self, **kwargs):
            raise OSError("libgobject-2.0-0 is missing")

    module = types.ModuleType("weasyprint")
    module.HTML = BoomHTML
    monkeypatch.setitem(sys.modules, "weasyprint", module)

    assert audit_cli.try_render_pdf("<html>report</html>", tmp_path / "a.pdf") is None


def test_teaser_is_a_paste_ready_120_to_150_words():
    teaser = audit_cli.build_teaser(_summary())

    assert 120 <= len(teaser.split()) <= 150
    # Plain text for an email body: no Markdown structure, no HTML, no smart
    # punctuation that turns into mojibake in a CRM text field.
    assert not teaser.startswith("#")
    assert "**" not in teaser and "<" not in teaser
    assert all(ord(char) < 128 for char in teaser)
    assert "\u2014" not in teaser


def test_teaser_reaches_the_word_floor_with_one_short_gap():
    findings = auditor.normalize_findings(
        [
            {"regulation": "ccpa_admt", "status": "Pass", "severity": "Low", "remediation_note": "Keep it current."},
            {"regulation": "colorado_sb26_189", "status": "Pass", "severity": "Low", "remediation_note": "Keep it current."},
            {"regulation": "nyc_ll144", "status": NA_STATUS, "remediation_note": "No AEDT described."},
            # One open gap with no quote is the shortest shape the teaser takes.
            {"regulation": "texas_traiga", "status": "Warning", "severity": "Medium", "evidence_quote": "", "remediation_note": "No testing evidence."},
        ]
    )
    summary = audit_cli.build_summary(
        company="Brightline",
        target="https://brightline.example/privacy",
        sources=[],
        document_chars=900,
        findings=findings,
        generated_at=NOW,
    )
    teaser = audit_cli.build_teaser(summary)
    assert 120 <= len(teaser.split()) <= 150
    assert "Texas TRAIGA" in teaser


def test_teaser_names_the_top_gaps_and_quotes_the_prospect():
    teaser = audit_cli.build_teaser(_summary())

    assert teaser.startswith("Acme:")
    assert "50/100" in teaser
    assert "Two gaps a buyer will flag first:" in teaser
    assert "- CA ADMT / CCPA (High):" in teaser
    assert "- CO SB 26-189 (Medium):" in teaser
    assert 'your own page says "We score applicants automatically."' in teaser
    # Only open gaps are named: the passing and out-of-scope frameworks stay out.
    assert "NYC LL 144 (" not in teaser
    assert "Texas TRAIGA (" not in teaser
    # The fix list is the ask at the end, not the copy: remediation steps stay
    # in the paid report.
    assert "Add a pre-use ADMT notice" not in teaser
    assert "Publish adverse-outcome" not in teaser


def test_teaser_shows_at_most_three_gaps_within_the_budget():
    findings = auditor.normalize_findings(
        [
            {
                "regulation": "ccpa_admt",
                "status": "Fail",
                "severity": "High",
                "evidence_quote": "Our model decides who gets an interview.",
            },
            {
                "regulation": "colorado_sb26_189",
                "status": "Warning",
                "severity": "Medium",
                "evidence_quote": "",
            },
            {
                "regulation": "texas_traiga",
                "status": "Warning",
                "severity": "Low",
                "evidence_quote": "Responsible AI, by design.",
            },
            {"regulation": "nyc_ll144", "status": "Pass", "severity": "None"},
        ]
    )
    summary = audit_cli.build_summary(
        company="Acme",
        target="https://acme.com/privacy",
        sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
        document_chars=4_200,
        findings=findings,
        generated_at=NOW,
    )
    teaser = audit_cli.build_teaser(summary)

    assert "Three gaps a buyer will flag first:" in teaser
    assert teaser.count("\n- ") == 3
    assert 120 <= len(teaser.split()) <= 150


def test_teaser_handles_a_clean_scan():
    findings = [
        {"regulation_id": regulation_id, "status": "Pass", "severity": "None"}
        for regulation_id in audit_cli.FRAMEWORK_ORDER
    ]
    summary = audit_cli.build_summary(
        company="Acme",
        target="https://acme.com/privacy",
        sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
        document_chars=4_200,
        findings=findings,
        generated_at=NOW,
    )
    teaser = audit_cli.build_teaser(summary)

    assert "No gaps stood out" in teaser
    assert "gaps a buyer will flag" not in teaser
    assert 120 <= len(teaser.split()) <= 150


def test_teaser_does_not_invent_gaps_for_frameworks_the_audit_skipped():
    # A partial findings list means the audit never graded those frameworks.
    # The report keeps them conservative (Warning), but outreach must not claim
    # a specific missing disclosure nobody observed.
    findings = [
        {
            "regulation_id": "ccpa_admt",
            "status": "Fail",
            "severity": "High",
            "evidence_quote": "We score applicants automatically.",
        }
    ]
    summary = audit_cli.build_summary(
        company="Acme",
        target="https://acme.com/privacy",
        sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
        document_chars=4_200,
        findings=findings,
        generated_at=NOW,
    )
    teaser = audit_cli.build_teaser(summary)

    assert "One gap a buyer will flag first:" in teaser
    assert "- CA ADMT / CCPA (High):" in teaser
    assert "CO SB 26-189 (" not in teaser
    assert "NYC LL 144 (" not in teaser
    assert "Texas TRAIGA (" not in teaser
    assert 120 <= len(teaser.split()) <= 150
    # The paid roadmap is a promise, so it only covers gaps the scan saw.
    roadmap = audit_cli.build_roadmap(summary)
    assert [row["framework"] for row in roadmap] == [
        "CA ADMT / CCPA",
        "All four frameworks",
    ]


def test_teaser_neither_praises_nor_accuses_an_ungraded_scan():
    # When the model grades nothing the auditor synthesises "returned no finding"
    # warnings. Outreach must not turn those into missing-disclosure claims, and
    # must not congratulate the prospect either.
    findings = auditor.normalize_findings([])
    summary = audit_cli.build_summary(
        company="Acme",
        target="https://acme.com/privacy",
        sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
        document_chars=4_200,
        findings=findings,
        generated_at=NOW,
    )
    teaser = audit_cli.build_teaser(summary)

    assert "Nothing conclusive came back" in teaser
    assert "No gaps stood out" not in teaser
    assert "gaps a buyer will flag" not in teaser
    assert "ungraded" in teaser
    assert 120 <= len(teaser.split()) <= 150
    # Unknown frameworks are not averaged into the score...
    assert summary["readiness"]["score"] is None
    # ...and never become promised roadmap work.
    assert [row["framework"] for row in audit_cli.build_roadmap(summary)] == [
        "All four frameworks"
    ]


def test_cli_teaser_prints_only_the_paste_text(monkeypatch, capsys, tmp_path):
    _isolate_dotenv(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(audit_cli, "validate_target", lambda raw: raw)
    page = scraper.Page(
        url="https://acme.com/privacy",
        text=(
            "=== SOURCE: privacy policy ===\n"
            "We score applicants automatically and keep the model outputs for a year. "
            "Candidates can ask for a human review by emailing our privacy team."
        ),
        sections=(scraper.Section("privacy", "https://acme.com/privacy", "text"),),
    )
    monkeypatch.setattr(audit_cli.scraper, "scrape", lambda url, **kwargs: page)
    monkeypatch.setattr(
        audit_cli.auditor, "audit_document", lambda text, **kwargs: FINDINGS
    )

    code = audit_cli.main(
        ["--teaser", "https://acme.com/privacy", "--company", "Acme", "--out-dir", str(tmp_path)]
    )

    captured = capsys.readouterr()
    assert code == 0
    # stdout is the deliverable and nothing else, so it pastes as-is.
    assert captured.out.startswith("Acme: I read your public privacy")
    assert "[audit]" not in captured.out
    assert 120 <= len(captured.out.split()) <= 151
    # Progress still reaches the terminal, just on stderr.
    assert "[audit] scanning" in captured.err
    # A teaser is not a delivery run: no Markdown, JSON, HTML or PDF is written.
    assert list(tmp_path.iterdir()) == []


def _isolate_dotenv(monkeypatch) -> None:
    """Keep the checks offline: a developer's real .env must not leak in."""
    monkeypatch.setattr(audit_cli, "load_dotenv", lambda *args, **kwargs: False)


def test_cli_requires_a_key_before_scanning(monkeypatch, capsys):
    _isolate_dotenv(monkeypatch)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert audit_cli.main(["https://acme.com"]) == 2
    assert "GROQ_API_KEY" in capsys.readouterr().err


def test_cli_blocks_private_targets(monkeypatch, capsys):
    _isolate_dotenv(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    assert audit_cli.main(["http://127.0.0.1:8000/api/health"]) == 2
    assert "Rejected target" in capsys.readouterr().err


def test_cli_scans_and_writes_both_exports(monkeypatch, tmp_path):
    _isolate_dotenv(monkeypatch)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(audit_cli, "validate_target", lambda raw: raw)
    page = scraper.Page(
        url="https://acme.com/privacy",
        text=(
            "=== SOURCE: privacy policy ===\n"
            "We score applicants automatically and keep the model outputs for a year. "
            "Candidates can ask for a human review by emailing our privacy team."
        ),
        sections=(scraper.Section("privacy", "https://acme.com/privacy", "text"),),
    )
    monkeypatch.setattr(audit_cli.scraper, "scrape", lambda url, **kwargs: page)
    monkeypatch.setattr(
        audit_cli.auditor, "audit_document", lambda text, **kwargs: FINDINGS
    )

    code = audit_cli.main(
        ["--url", "https://acme.com/privacy", "--company", "Acme", "--out-dir", str(tmp_path)]
    )

    assert code == 0
    exports = sorted(path.name for path in Path(tmp_path).iterdir())
    assert len(exports) >= 3
    assert any(name.startswith("audit_acme_") and name.endswith(".md") for name in exports)
    assert any(name.startswith("audit_acme_") and name.endswith(".json") for name in exports)
    assert any(name.startswith("audit_acme_") and name.endswith(".html") for name in exports)
    assert all(name.startswith("audit_acme_") for name in exports)


def test_teaser_does_not_praise_a_policy_where_nothing_applied():
    # A generic privacy policy can grade every framework N/A. That is "unknown",
    # not "all disclosures present", so outreach must not sound like a clean bill.
    findings = auditor.normalize_findings(
        [
            {
                "regulation": regulation_id,
                "status": NA_STATUS,
                "remediation_note": "No automated decision-making is described.",
            }
            for regulation_id in audit_cli.FRAMEWORK_ORDER
        ]
    )
    summary = audit_cli.build_summary(
        company="Acme",
        target="https://acme.com/privacy",
        sources=[{"kind": "privacy", "url": "https://acme.com/privacy"}],
        document_chars=1_200,
        findings=findings,
        generated_at=NOW,
    )
    teaser = audit_cli.build_teaser(summary)

    assert summary["readiness"]["score"] is None
    assert 120 <= len(teaser.split()) <= 150
    assert "ungraded" in teaser
    assert "Nothing conclusive came back" in teaser
    assert "read present" not in teaser
    assert "No gaps stood out" not in teaser
