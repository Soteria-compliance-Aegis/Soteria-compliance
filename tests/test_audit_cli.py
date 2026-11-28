"""Offline checks for the client-delivery audit CLI."""

from __future__ import annotations

import json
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


def test_write_summary_emits_markdown_and_json(tmp_path):
    markdown_path, json_path = audit_cli.write_summary(_summary(), tmp_path)
    assert markdown_path.parent == json_path.parent == tmp_path
    assert markdown_path.suffix == ".md" and json_path.suffix == ".json"
    assert markdown_path.stem == json_path.stem
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["report"] == audit_cli.REPORT_TITLE
    assert [item["id"] for item in payload["frameworks"]] == list(
        audit_cli.FRAMEWORK_ORDER
    )
    assert payload["priorityActions"][0]["framework"] == "CA ADMT / CCPA"
    assert "Technical AI risk assessment" in markdown_path.read_text(encoding="utf-8")


def test_cli_requires_a_key_before_scanning(monkeypatch, capsys):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert audit_cli.main(["https://acme.com"]) == 2
    assert "GROQ_API_KEY" in capsys.readouterr().err


def test_cli_blocks_private_targets(monkeypatch, capsys):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    assert audit_cli.main(["http://127.0.0.1:8000/api/health"]) == 2
    assert "Rejected target" in capsys.readouterr().err


def test_cli_scans_and_writes_both_exports(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(audit_cli, "validate_target", lambda raw: raw)
    page = scraper.Page(
        url="https://acme.com/privacy",
        text="=== SOURCE: privacy policy ===\nWe score applicants automatically.",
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
    assert len(exports) == 2
    assert any(name.startswith("audit_acme_") and name.endswith(".md") for name in exports)
    assert any(name.startswith("audit_acme_") and name.endswith(".json") for name in exports)
