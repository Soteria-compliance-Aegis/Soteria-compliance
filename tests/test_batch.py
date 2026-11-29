"""Offline checks for batch prospecting: CSV in, PDFs and outreach CSV out."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

import pytest

import audit_cli
import auditor
import scraper
from app.services.teaser import from_summary

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)

PAGE_TEXT = (
    "=== SOURCE: privacy policy / privacy notice — https://acme.com/privacy ===\n"
    "We score applicants automatically and keep the model outputs for a year. "
    "Candidates can ask for a human review by emailing our privacy team. "
) * 3

PAGE = scraper.Page(
    url="https://acme.com/privacy",
    text=PAGE_TEXT,
    sections=(scraper.Section("privacy", "https://acme.com/privacy", "text"),),
)


def _findings() -> list[dict]:
    return auditor.normalize_findings(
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
                "status": "Pass",
                "severity": "None",
                "evidence_quote": "",
                "remediation_note": "Keep the audit summary current.",
            },
            {
                "regulation": "texas_traiga",
                "status": "Pass",
                "severity": "None",
                "evidence_quote": "",
                "remediation_note": "Keep the testing summary current.",
            },
        ]
    )


def _write_prospects(tmp_path: Path, *rows: dict[str, str]) -> Path:
    path = tmp_path / "prospects.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=audit_cli.BATCH_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _patch_batch(
    monkeypatch,
    *,
    findings: list[dict] | None = None,
    pdf: bool = True,
    scrape=None,
) -> None:
    """Run the batch offline: no network, no model, no real PDF engine."""
    monkeypatch.setattr(audit_cli, "load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(
        audit_cli.scraper, "scrape", scrape or (lambda url, **kwargs: PAGE)
    )
    monkeypatch.setattr(
        audit_cli.auditor,
        "audit_document",
        lambda text, **kwargs: findings if findings is not None else _findings(),
    )

    def fake_pdf(html_text: str, path: Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"%PDF-1.7 fake")
        return Path(path)

    monkeypatch.setattr(
        audit_cli, "try_render_pdf", fake_pdf if pdf else (lambda html, path: None)
    )


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _prospect(**overrides: str) -> dict[str, str]:
    row = {
        "company_name": "Acme, Inc.",
        "website_url": "https://acme.com",
        "privacy_policy_url": "https://acme.com/privacy",
        "founder_name": "Ada Lovelace",
        "founder_email": "ada@acme.com",
    }
    row.update(overrides)
    return row


def test_load_prospects_accepts_excel_bom_and_skips_blank_rows(tmp_path):
    path = tmp_path / "prospects.csv"
    path.write_text(
        "\ufeffcompany_name,website_url,privacy_policy_url,founder_name,founder_email\n"
        "Acme,https://acme.com,https://acme.com/privacy,Ada Lovelace,ada@acme.com\n"
        ",,,,\n",
        encoding="utf-8",
    )

    assert audit_cli.load_prospects(path) == [
        {
            "company_name": "Acme",
            "website_url": "https://acme.com",
            "privacy_policy_url": "https://acme.com/privacy",
            "founder_name": "Ada Lovelace",
            "founder_email": "ada@acme.com",
            "row": "2",
        }
    ]


def test_load_prospects_names_the_missing_columns(tmp_path):
    path = tmp_path / "prospects.csv"
    path.write_text("company_name,website_url\nAcme,https://acme.com\n", encoding="utf-8")

    with pytest.raises(ValueError) as caught:
        audit_cli.load_prospects(path)
    assert "privacy_policy_url" in str(caught.value)
    assert "founder_email" in str(caught.value)


def test_batch_writes_pdfs_outreach_csv_and_errors(tmp_path, monkeypatch):
    source = _write_prospects(
        tmp_path,
        _prospect(),
        _prospect(
            company_name="Blocked Co",
            website_url="http://127.0.0.1/",
            privacy_policy_url="",
            founder_name="Grace Hopper",
            founder_email="grace@blocked.example",
        ),
    )
    _patch_batch(monkeypatch)

    code = audit_cli.main(["--batch", str(source), "--out-dir", str(tmp_path)])

    assert code == 0
    assert sorted(path.name for path in (tmp_path / "reports").iterdir()) == [
        "acme-inc_audit.pdf"
    ]
    assert (tmp_path / "reports" / "acme-inc_audit.pdf").read_bytes().startswith(
        b"%PDF"
    )

    ready = _read_csv(tmp_path / "outreach_ready.csv")
    assert len(ready) == 1
    row = ready[0]
    expected_score = audit_cli.readiness_score(audit_cli.select_findings(_findings()))
    assert row["company_name"] == "Acme, Inc."
    assert row["founder_email"] == "ada@acme.com"
    assert row["readiness_score"] == str(expected_score)
    assert row["readiness_verdict"] == "Remediation required"
    assert row["pdf_path"] == str(tmp_path / "reports" / "acme-inc_audit.pdf")
    assert row["email_subject"] == "Acme, Inc.: 2 AI disclosure gaps a buyer will flag"

    body = row["email_body"]
    assert body.startswith("Hi Ada,")
    assert "CA ADMT / CCPA (High)" in body
    assert "CO SB 26-189 (Medium)" in body
    # No attachments, links or scanned-URL list: plain text only.
    assert "http" not in body.lower()
    assert "www." not in body.lower()
    assert "Pages read:" not in body
    assert body.count("\n- ") <= 2

    errors = _read_csv(tmp_path / "batch_errors.csv")
    assert len(errors) == 1
    assert errors[0]["company_name"] == "Blocked Co"
    assert errors[0]["stage"] == "target"
    assert "blocked_host" in errors[0]["error"]


def test_one_failed_prospect_does_not_stop_the_next(tmp_path, monkeypatch):
    def flaky_scrape(url, **kwargs):
        if "broken" in url:
            raise RuntimeError("connection reset")
        return PAGE

    source = _write_prospects(
        tmp_path,
        _prospect(company_name="Broken", privacy_policy_url="https://example.com/broken"),
        _prospect(company_name="Acme"),
    )
    _patch_batch(monkeypatch, scrape=flaky_scrape)

    code = audit_cli.main(["--batch", str(source), "--out-dir", str(tmp_path)])

    assert code == 0
    ready = _read_csv(tmp_path / "outreach_ready.csv")
    assert [row["company_name"] for row in ready] == ["Acme"]
    errors = _read_csv(tmp_path / "batch_errors.csv")
    assert [row["stage"] for row in errors] == ["fetch"]
    assert "connection reset" in errors[0]["error"]


def test_batch_without_a_pdf_engine_keeps_the_row_and_logs_it(tmp_path, monkeypatch):
    source = _write_prospects(tmp_path, _prospect())
    _patch_batch(monkeypatch, pdf=False)

    code = audit_cli.main(["--batch", str(source), "--out-dir", str(tmp_path)])

    assert code == 0
    row = _read_csv(tmp_path / "outreach_ready.csv")[0]
    assert row["pdf_path"] == ""
    assert row["email_subject"]
    assert (tmp_path / "reports" / "acme-inc_audit.html").exists()
    errors = _read_csv(tmp_path / "batch_errors.csv")
    assert [item["stage"] for item in errors] == ["pdf"]


def test_batch_returns_one_when_every_row_fails(tmp_path, monkeypatch):
    source = _write_prospects(
        tmp_path, _prospect(company_name="Blocked", privacy_policy_url="http://10.0.0.5/")
    )
    _patch_batch(monkeypatch)

    assert audit_cli.main(["--batch", str(source), "--out-dir", str(tmp_path)]) == 1
    assert _read_csv(tmp_path / "outreach_ready.csv") == []
    assert len(_read_csv(tmp_path / "batch_errors.csv")) == 1


def test_batch_requires_a_model_key(tmp_path, monkeypatch):
    source = _write_prospects(tmp_path, _prospect())
    monkeypatch.setattr(audit_cli, "load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    assert audit_cli.main(["--batch", str(source), "--out-dir", str(tmp_path)]) == 2
    assert not (tmp_path / "outreach_ready.csv").exists()


def test_batch_defaults_to_prospects_csv(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "prospects.csv").write_text(
        ",".join(audit_cli.BATCH_COLUMNS) + "\n", encoding="utf-8"
    )

    args = audit_cli.parse_args(["--batch"])
    assert args.batch == audit_cli.DEFAULT_BATCH_CSV


def test_teaser_service_caps_the_gaps_for_email():
    findings = auditor.normalize_findings(
        [
            {
                "regulation": "ccpa_admt",
                "status": "Fail",
                "severity": "High",
                "evidence_quote": "We score applicants automatically.",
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

    assert len(from_summary(summary).top_gaps) == 3
    capped = from_summary(summary, max_gaps=2)
    assert len(capped.top_gaps) == 2
    assert "Two gaps a buyer will flag first:" in capped.cold_outreach
    assert capped.cold_outreach.count("\n- ") == 2
    assert 120 <= len(capped.cold_outreach.split()) <= 150


def test_strip_email_links_removes_urls_and_the_pages_read_line():
    teaser = (
        "Pages read: https://acme.com/privacy, https://acme.com/security.\n"
        "Acme: a sentence with https://acme.com/a/long/path and www.acme.com inside."
    )

    stripped = audit_cli.strip_email_links(teaser)

    assert stripped == "Acme: a sentence with and inside."
    assert "http" not in stripped.lower()
    assert "www." not in stripped.lower()


def test_batch_email_has_a_fallback_greeting_without_a_founder_name(tmp_path, monkeypatch):
    source = _write_prospects(tmp_path, _prospect(founder_name=""))
    _patch_batch(monkeypatch)

    assert audit_cli.main(["--batch", str(source), "--out-dir", str(tmp_path)]) == 0
    body = _read_csv(tmp_path / "outreach_ready.csv")[0]["email_body"]
    assert body.startswith("Hi,\n")
