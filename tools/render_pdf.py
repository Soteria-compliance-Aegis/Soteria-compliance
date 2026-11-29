"""Render a saved audit HTML report to PDF with the local WeasyPrint install.

    python tools/render_pdf.py output/sample/audit_x.html output/sample/audit_x.pdf
"""

from __future__ import annotations

import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from weasyprint import HTML  # noqa: E402 - needs the env var above on Windows


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: render_pdf.py <report.html> <report.pdf>", file=sys.stderr)
        return 2
    source, target = Path(argv[1]), Path(argv[2])
    if not source.is_file():
        print(f"missing report: {source}", file=sys.stderr)
        return 1
    pdf = HTML(string=source.read_text(encoding="utf-8"), base_url=str(source.parent)).write_pdf()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(pdf)
    print(f"wrote {target} ({len(pdf)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
