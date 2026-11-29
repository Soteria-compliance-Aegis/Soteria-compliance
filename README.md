# Aegis compliance workspace

A local dashboard for the Aegis audit engine, built on the Fusion energy
template's design system (pure black, fire and plasma light).

Upload a privacy policy, terms of service or AI disclosure as **PDF, DOCX or
TXT** and it is graded against the rubrics in `rules.py`: California ADMT /
CCPA, Texas TRAIGA, NYC Local Law 144, FTC Section 5 and India's DPDP Act.
Findings are split into **Fail**, **Warning**, **Pass** and **N/A (Out of
Scope)**, each with the exact evidence quote (or an explicit "disclosure gap")
and a concrete remediation.

Technical AI risk assessment, not legal advice.

## Run it

```sh
npm install
.venv/Scripts/python.exe -m pip install -r requirements.txt

npm run build
.venv/Scripts/python.exe server.py        # http://127.0.0.1:8000
```

`GROQ_API_KEY` must be in `.env` and is never committed. Uploaded text stays on
this machine; only the audit call goes to Groq, inside the same 8,000 TPM
budget the CLI uses. Every audit in the server process shares **one** sliding
window (`auditor.shared_budget()`), so two uploads started at the same time
queue behind the cap instead of each spending it in full; `GET /api/health`
reports the current `tokenBudget`.

## Develop

```sh
.venv/Scripts/python.exe server.py        # API on :8000
npm run dev                               # Vite on :5303, proxies /api
```

- `src/pages/Workspace.tsx` — overview, document library and audit detail.
- `src/lib/aegis.ts` — typed API client.
- `src/styles.css` — the template's tokens (kept as shipped).
- `server.py` — FastAPI + SQLite (`data/aegis.db`); calls `auditor.py` and
  `reporter.py` directly. Uploads are truncated at `DEFAULT_MAX_CHARS` exactly
  like a scraped page.

## Frontend handoff (Vercel or any other host)

`src/` is the client, and it calls the API with same-origin relative paths
(`/api/...`). A hosted frontend, Vercel included, therefore needs a rewrite that
forwards `/api/*` to the engine:

```json
{ "rewrites": [{ "source": "/api/(.*)", "destination": "https://api.yourdomain.com/api/$1" }] }
```

If the browser calls the API on another origin directly instead of through a
rewrite, add that exact origin to `ALLOWED_ORIGINS` on the server
(comma-separated, no trailing slash) and send `Authorization: Bearer <key>`.
With `AEGIS_ENV=prod` the server refuses to start without `AEGIS_API_KEY`;
`X-API-Key: <key>` is accepted as an alternative to the bearer header.

`VITE_AEGIS_API_KEY` is inlined at build time, so it ships to the browser. It is
a shared client key, not a per-user secret: rotate it in `AEGIS_API_KEY` and
rebuild the frontend.

### Downloads

Every download route sets `Content-Disposition: attachment`. A plain `<a href>`
cannot carry the bearer header, so the workspace fetches the response and saves
it from a blob (`saveResponseBlob` in `src/lib/aegis.ts`); do the same in any
other client.

| Route | Body | Filename |
| --- | --- | --- |
| `GET /api/documents/{id}/report` | full audit, Markdown | `{document}-full.md` |
| `GET /api/documents/{id}/report?kind=teaser` | outreach tier, plain text | `{document}-teaser.txt` |
| `GET /api/documents/{id}/pdf` | full report PDF, or print-ready HTML when no PDF engine | `{document}-full.pdf` / `.html` |
| `GET /api/documents/{id}/pdf?kind=teaser` | one-page executive teaser PDF | `{company}_teaser_audit.pdf` |

`{id}` is a document id from `GET /api/documents`; an id from another tenant
reads as `404`. All four answer `409` until the document has been audited and
`400` for an unknown `kind`. The teaser PDF is always `application/pdf` and
never spans a second page: navy header, scorecard badge (HIGH RISK / MODERATE /
READY, or NOT ASSESSED when the audit carries no score), top three gaps, three
remediation lines, contact banner and a `Page 1 of 1` footer. The full PDF falls
back to `text/html` when the server has no PDF engine, so check `Content-Type`
before choosing a file extension.

## CLI

```sh
.venv/Scripts/python.exe main.py --url https://example.com --out-dir output
```

`audit_cli.py` is the client-delivery CLI: it probes the target's privacy,
security and AI pages, then writes Markdown, JSON, HTML and PDF exports named
after the client.

```sh
.venv/Scripts/python.exe audit_cli.py https://acme.com --company "Acme, Inc."
```

For cold outreach, `--teaser` prints a 120-150 word plain-text teardown instead
of writing the exports, and `--teaser-pdf` writes the same one-page executive
PDF the API serves at `?kind=teaser`:

```sh
.venv/Scripts/python.exe audit_cli.py https://acme.com --company "Acme, Inc." \
  --teaser --teaser-pdf --out-dir output
# → output/acme-inc_teaser_audit.pdf
```

`--teaser-pdf` also works on its own (full exports plus the teaser PDF). With
`--teaser` the progress line goes to stderr, so stdout stays paste-ready. The
file is named `<company-slug>_teaser_audit.pdf`.

## Checks

```sh
.venv/Scripts/python.exe tests/test_offline.py   # audit engine, offline
npm run typecheck                               # workspace
```
