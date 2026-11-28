import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { ArrowLeft, ArrowUpRight, Bug, Download, FileText, Filter, Globe, Printer, RefreshCw, ShieldCheck, Trash2, Wrench } from 'lucide-react'

import { SoteriaLogo } from '../components/Brand'
import { Button, buttonClass } from '../components/Button'
import { Card } from '../components/Card'
import { Badge, Chip, EmptyState, Notice } from '../components/Controls'
import { Field, Input } from '../components/Field'
import { Eyebrow } from '../components/Typography'
import { AegisPipeline } from '../components/AegisPipeline'
import { AegisReading } from '../components/AegisReading'
import { BuyerReadinessSummary, clauseNote } from '../components/BuyerReadiness'
import type { ClauseReport } from '../components/BuyerReadiness'
import { OverviewHero } from '../components/HeroSequence'
import { RemediationBreakdown } from '../components/Remediation'
import { BriefForm } from '../components/BriefForm'
import { UploadPanel } from '../components/UploadPanel'
import { ArtifactsPage } from './Artifacts'
import { Console } from './Console'
import { NotFound } from './NotFound'
import { BriefReport } from './BriefReport'
import { DiffReport } from './DiffReport'
import { FootprintAudit } from './FootprintAudit'
import { Monitoring } from './Monitoring'
import { RedTeamLab, RedTeamReport } from './RedTeamLab'
import {
  deleteDocument,
  fetchDocument,
  fetchDocuments,
  fetchHealth,
  fetchStats,
  formatBytes,
  formatWhen,
  isAuthError,
  openFindings,
  reauditDocument,
  remediationOf,
  downloadReport,
  downloadFullReport,
  uploadDocument,
} from '../lib/aegis'
import type { Counts, DocumentDetail, DocumentSummary, Finding, Health, Stats, Status } from '../lib/aegis'
import { cx } from '../lib/cx'
import { Link, navigate, useLocation } from '../lib/router'

/* ------------------------------------------------------------------ */
/* Shared                                                             */
/* ------------------------------------------------------------------ */

type DocumentDetailView = DocumentDetail & { clauseReport?: ClauseReport | null }

const STATUS_STYLE: Record<Status, string> = {
  Fail: 'bg-fire-1/15 text-fire-3 ring-1 ring-inset ring-fire-1/35',
  Warning: 'bg-white/[0.07] text-fire-2 ring-1 ring-inset ring-fire-2/25',
  Pass: 'bg-success/12 text-success ring-1 ring-inset ring-success/25',
  'N/A (Out of Scope)': 'bg-white/[0.05] text-faint ring-1 ring-inset ring-white/10',
}

const STATUS_LABEL: Record<Status, string> = {
  Fail: 'Fail',
  Warning: 'Warning',
  Pass: 'Pass',
  'N/A (Out of Scope)': 'N/A',
}

function StatusPill({ status }: { status: Status }) {
  return (
    <span className={cx('inline-flex h-7 items-center gap-2 rounded-control px-3 text-[13px] font-medium', STATUS_STYLE[status])}>
      <span className="round size-1.5 rounded-full bg-current" aria-hidden />
      {STATUS_LABEL[status]}
    </span>
  )
}

function StatePill({ doc }: { doc: DocumentSummary }) {
  if (doc.status === 'error') return <Badge tone="fire">Failed</Badge>
  if (doc.status === 'queued' || doc.status === 'auditing') return <Badge tone="plasma" pulse>{doc.status === 'queued' ? 'Queued' : 'Auditing'}</Badge>
  if (doc.counts.fail > 0) return <Badge tone="fire">{doc.counts.fail} fail</Badge>
  if (doc.counts.warning > 0) return <Badge tone="neutral">{doc.counts.warning} gap</Badge>
  return <Badge tone="success">Clean</Badge>
}

function CountBar({ counts }: { counts: Counts }) {
  const total = Math.max(1, counts.fail + counts.warning + counts.pass + counts.na)
  const segments = [
    { count: counts.fail, tone: 'bg-fire-1' },
    { count: counts.warning, tone: 'bg-fire-2' },
    { count: counts.pass, tone: 'bg-success' },
    { count: counts.na, tone: 'bg-white/20' },
  ]
  return (
    <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-white/10" aria-hidden>
      {segments.map((segment, index) =>
        segment.count > 0 ? <div key={index} className={cx('h-full', segment.tone)} style={{ width: `${(segment.count / total) * 100}%` }} /> : null,
      )}
    </div>
  )
}

function DocumentTable({ docs, onDelete }: { docs: DocumentSummary[]; onDelete?: (doc: DocumentSummary) => void }) {
  return (
    <div className="-mx-5 overflow-x-auto sm:-mx-6" role="region" aria-label="Audited documents" tabIndex={0}>
      <table className="w-full min-w-[880px] text-left text-[14px]">
        <thead>
          <tr className="border-b border-white/10 text-[13px] text-faint">
            <th scope="col" className="py-2.5 pl-5 pr-3 font-normal sm:pl-6">
              Document
            </th>
            <th scope="col" className="px-3 py-2.5 font-normal">
              Open gaps
            </th>
            <th scope="col" className="px-3 py-2.5 font-normal">
              Passing
            </th>
            <th scope="col" className="px-3 py-2.5 font-normal">
              N/A
            </th>
            <th scope="col" className="px-3 py-2.5 font-normal">
              State
            </th>
            <th scope="col" className="py-2.5 pl-3 pr-5 text-right font-normal sm:pr-6">
              Uploaded
            </th>
          </tr>
        </thead>
        <tbody>
          {docs.map((doc) => (
            <tr key={doc.id} className="group border-b border-white/[0.07] last:border-0 hover:bg-white/[0.03]">
              <td className="py-3 pl-5 pr-3 sm:pl-6">
                <div className="flex min-h-10 items-center gap-3">
                  <span className="grid size-9 shrink-0 place-items-center rounded-[12px] bg-white/[0.06] text-white/60">
                    <FileText className="size-4" aria-hidden />
                  </span>
                  <span className="min-w-0">
                    <Link
                      href={`/documents/${doc.id}`}
                      className="block max-w-[320px] truncate text-white group-hover:underline group-hover:decoration-white/30 group-hover:underline-offset-4"
                    >
                      {doc.name}
                    </Link>
                    <span className="block text-[13px] text-faint">
                      {doc.fileType.toUpperCase()} · {formatBytes(doc.sizeBytes)} · {doc.chars.toLocaleString()} chars
                    </span>
                  </span>
                </div>
              </td>
              <td className="px-3 py-3">
                <div className="flex items-center gap-2.5">
                  <span className="tabular-nums text-soft">{doc.counts.fail + doc.counts.warning}</span>
                  <span className="w-[84px]">
                    <CountBar counts={doc.counts} />
                  </span>
                </div>
              </td>
              <td className="tabular-nums px-3 py-3 text-soft">{doc.counts.pass}</td>
              <td className="tabular-nums px-3 py-3 text-soft">{doc.counts.na}</td>
              <td className="px-3 py-3">
                <StatePill doc={doc} />
              </td>
              <td className="py-3 pl-3 pr-5 text-right text-[13px] text-faint sm:pr-6">
                <span className="inline-flex items-center gap-2">
                  <span className="tabular-nums">{formatWhen(doc.createdAt)}</span>
                  {onDelete ? (
                    <button
                      type="button"
                      onClick={() => onDelete(doc)}
                      aria-label={`Delete ${doc.name}`}
                      className="grid size-8 place-items-center rounded-[10px] text-faint transition-colors hover:bg-white/10 hover:text-danger"
                    >
                      <Trash2 className="size-4" aria-hidden />
                    </button>
                  ) : null}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Panel({ title, action, children, className }: { title: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <Card tone="plain" className={cx('p-5 sm:p-6', className)}>
      <div className="mb-5 flex min-h-8 flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <h2 className="text-[16px] font-medium text-white">{title}</h2>
        {action}
      </div>
      {children}
    </Card>
  )
}

function Loading({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-3 py-6 text-[14px] text-muted">
      <span className="size-4 animate-spin rounded-full border-2 border-white/20 border-t-white/80" aria-hidden />
      {label}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/* Overview                                                           */
/* ------------------------------------------------------------------ */

function Overview() {
  const [docs, setDocs] = useState<DocumentSummary[] | null>(null)
  const [stats, setStats] = useState<Stats | null>(null)
  const [health, setHealth] = useState<Health | null>(null)
  const [loadError, setLoadError] = useState<{ message: string; auth: boolean } | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const reload = useCallback(async () => {
    try {
      const [list, totals] = await Promise.all([fetchDocuments(), fetchStats()])
      setDocs(list)
      setStats(totals)
      setLoadError(null)
    } catch (error) {
      setLoadError({ message: (error as Error).message, auth: isAuthError(error) })
      setDocs([])
    }
  }, [])

  useEffect(() => {
    void reload()
    fetchHealth()
      .then(setHealth)
      .catch(() => setHealth(null))
  }, [reload])

  const running = (docs ?? []).some((doc) => doc.status === 'queued' || doc.status === 'auditing')
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => void reload(), 3000)
    return () => window.clearInterval(timer)
  }, [running, reload])

  const upload = async (file: File) => {
    setBusy(true)
    setUploadError(null)
    try {
      const doc = await uploadDocument(file)
      navigate(`/documents/${doc.id}`)
    } catch (error) {
      setUploadError((error as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const rubrics: { id: string; name: string }[] = health?.regulations.length
    ? health.regulations.map((regulation) => ({ id: regulation.id, name: regulation.name }))
    : [
        { id: 'ccpa_admt', name: 'California ADMT / CCPA' },
        { id: 'texas_traiga', name: 'Texas TRAIGA' },
        { id: 'nyc_ll144', name: 'NYC Local Law 144' },
        { id: 'colorado_sb26_189', name: 'Colorado SB 26-189' },
        { id: 'ftc_section5', name: 'FTC Section 5 (AI-washing)' },
        { id: 'illinois_hb3773', name: 'Illinois HB 3773' },
        { id: 'india_dpdp', name: 'India DPDP Act' },
      ]

  return (
    <>
      <OverviewHero />

      <AegisReading />

      <AegisPipeline />

      <div className="grid gap-2 md:grid-cols-3">
        {[
          {
            step: '1',
            title: 'Footprint & policy audit',
            body: 'Fetch the live homepage and privacy policy, then grade every public promise against the disclosure behind it.',
            href: '/audit',
            icon: Globe,
          },
          {
            step: '2',
            title: 'Red-team lab',
            body: 'Run eight bounded probes for AI disclosure, prompt injection, PII leakage and decision guardrails.',
            href: '/redteam',
            icon: Bug,
          },
          {
            step: '3',
            title: 'Fix artifacts & export',
            body: 'Draft the disclosure notice, vendor checklist and buyer FAQ from the evidence, ready for counsel review.',
            href: '/artifacts',
            icon: Wrench,
          },
        ].map((flow) => (
          <Link key={flow.href} href={flow.href} className="group block">
            <Card tone="plain" className="h-full p-5 transition-colors group-hover:bg-surface-2">
              <div className="flex items-center justify-between gap-3">
                <span className="flex items-center gap-2 text-[12px] font-medium text-faint">
                  <span className="grid size-6 place-items-center rounded-full bg-white/[0.07] text-[12px] text-soft">{flow.step}</span>
                  Workflow {flow.step}
                </span>
                <flow.icon className="size-4 text-fire-2" aria-hidden />
              </div>
              <h2 className="mt-3 text-[15px] font-medium text-white group-hover:underline group-hover:decoration-white/30 group-hover:underline-offset-4">
                {flow.title}
              </h2>
              <p className="mt-1.5 text-[13px] leading-relaxed text-muted">{flow.body}</p>
            </Card>
          </Link>
        ))}
      </div>

      <div className="mt-2">
        <span className="text-[12px] text-faint">Existing flows · policy document audit and the one-page public footprint brief</span>
      </div>

      {loadError ? (
        <Notice
          tone="error"
          title={loadError.auth ? "This workspace's API key was rejected" : "The Soteria API is not answering"}
          className="mb-3"
        >
          {loadError.message}
          {loadError.auth ? (
            <> Set <span className="font-mono text-[13px]">VITE_AEGIS_API_KEY</span> to the key the server expects, then rebuild.</>
          ) : (
            <> Start it with <span className="font-mono text-[13px]">python server.py</span>.</>
          )}
        </Notice>
      ) : null}

      {health && !health.keyConfigured ? (
        <Notice tone="error" title="GROQ_API_KEY is missing" className="mb-3">
          Add it to <span className="font-mono text-[13px]">.env</span>; uploads will fail until then.
        </Notice>
      ) : null}

      <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
        {[
          { label: 'Policies on file', value: stats ? String(stats.documents) : '—', tone: 'text-white' },
          { label: 'Open gaps', value: stats ? String(stats.open) : '—', tone: 'text-fire-2' },
          { label: 'High severity', value: stats ? String(stats.high) : '—', tone: 'text-fire-3' },
          { label: 'Out of scope', value: stats ? String(stats.na) : '—', tone: 'text-muted' },
        ].map((kpi) => (
          <Card key={kpi.label} tone="plain" className="p-5">
            <div className="text-[13px] text-faint">{kpi.label}</div>
            <div className={cx('display mt-2 text-[32px] tabular-nums', kpi.tone)}>{kpi.value}</div>
          </Card>
        ))}
      </div>

      <div className="mt-2 grid gap-2 xl:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
        <Card id="brief" tone="plain" className="relative p-5 sm:p-6">
          <div
            aria-hidden
            className="pointer-events-none absolute -top-32 left-1/2 h-64 w-[460px] -translate-x-1/2 rounded-full bg-fire-1/20 blur-[90px]"
          />
          <div className="relative mb-4 flex items-center justify-between gap-4">
            <h2 className="text-[16px] font-medium text-white">New mini-audit</h2>
            <span className="text-[13px] text-faint">homepage × privacy policy</span>
          </div>
          <div className="relative">
            <BriefForm onDone={(brief) => navigate(`/brief/${brief.id}`)} />
          </div>
          <p className="relative mt-5 text-[13px] leading-relaxed text-faint">
            Both documents are capped before they reach Groq. The brief keeps only the three highest-confidence gaps and quotes the exact
            text behind each one — missing disclosure is framed as an upcoming 2027 deadline, never as legal advice.
          </p>
        </Card>

        <Panel title="Regulations covered">
          <ul className="divide-y divide-white/[0.07]">
            {rubrics.map((rubric) => (
              <li key={rubric.id} className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
                <ShieldCheck className="mt-0.5 size-4 shrink-0 text-fire-2" aria-hidden />
                <span className="min-w-0">
                  <span className="block text-[14px] text-soft">{rubric.name}</span>
                  <span className="block font-mono text-[12px] text-faint">{rubric.id}</span>
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-5 text-[13px] leading-relaxed text-faint">
            Applicability is decided before grading, so a consumer privacy notice is never failed for missing a hiring-bias audit.
          </p>
        </Panel>
      </div>

      <Card id="upload" tone="plain" className="mt-2 p-5 sm:p-6">
        <div className="mb-4 flex items-center justify-between gap-4">
          <h2 className="text-[16px] font-medium text-white">Upload a policy file</h2>
          <span className="text-[13px] text-faint">existing document audit</span>
        </div>
        <UploadPanel onFile={upload} busy={busy} error={uploadError} />
      </Card>

      <Panel
        className="mt-2"
        title="Recent audits"
        action={
          <Link href="/documents" className="inline-flex min-h-10 items-center gap-1.5 text-[14px] text-muted transition-colors hover:text-white">
            All documents
            <ArrowUpRight className="size-4" aria-hidden />
          </Link>
        }
      >
        {docs === null ? (
          <Loading label="Loading documents…" />
        ) : docs.length === 0 ? (
          <EmptyState title="No policies audited yet" body="Drop a PDF, DOCX or TXT above to run the first audit for this workspace." />
        ) : (
          <DocumentTable docs={docs.slice(0, 6)} />
        )}
      </Panel>
    </>
  )
}

/* ------------------------------------------------------------------ */
/* Library                                                            */
/* ------------------------------------------------------------------ */

type Filter = 'all' | 'open' | 'clean' | 'error'

function Library() {
  const [docs, setDocs] = useState<DocumentSummary[] | null>(null)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [error, setError] = useState<string | null>(null)
  const [removing, setRemoving] = useState<DocumentSummary | null>(null)

  const reload = useCallback(async () => {
    try {
      setDocs(await fetchDocuments())
      setError(null)
    } catch (caught) {
      setError((caught as Error).message)
      setDocs([])
    }
  }, [])

  useEffect(() => {
    void reload()
  }, [reload])

  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return (docs ?? []).filter((doc) => {
      if (needle && !doc.name.toLowerCase().includes(needle)) return false
      if (filter === 'open') return doc.counts.open > 0
      if (filter === 'clean') return doc.status === 'ready' && doc.counts.open === 0
      if (filter === 'error') return doc.status === 'error'
      return true
    })
  }, [docs, query, filter])

  const remove = async () => {
    if (!removing) return
    try {
      await deleteDocument(removing.id)
      setRemoving(null)
      await reload()
    } catch (caught) {
      setError((caught as Error).message)
    }
  }

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-4 pt-10 pb-6">
        <div>
          <Eyebrow tone="muted">Library</Eyebrow>
          <h1 className="display mt-2 text-[36px] sm:text-[44px]">
            Documents <span className="tabular-nums text-muted">{docs?.length ?? 0}</span>
          </h1>
        </div>
        <Link href="/" className="inline-flex min-h-10 items-center gap-1.5 text-[14px] text-muted transition-colors hover:text-white">
          New audit
          <ArrowUpRight className="size-4" aria-hidden />
        </Link>
      </div>

      {error ? (
        <Notice tone="error" className="mb-3">
          {error}
        </Notice>
      ) : null}

      <Card tone="plain" className="p-5 sm:p-6">
        <div className="mb-5 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="sm:w-[320px]">
            <Field label="Search documents">
              {(props) => <Input {...props} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="File name" />}
            </Field>
          </div>
          <div className="flex flex-wrap gap-2">
            {(
              [
                ['all', 'All'],
                ['open', 'Open gaps'],
                ['clean', 'Clean'],
                ['error', 'Failed'],
              ] as [Filter, string][]
            ).map(([value, label]) => (
              <Chip key={value} selected={filter === value} onClick={() => setFilter(value)}>
                {label}
              </Chip>
            ))}
          </div>
        </div>

        {docs === null ? (
          <Loading label="Loading documents…" />
        ) : rows.length === 0 ? (
          <EmptyState
            title="No documents match"
            body="Try a different name, or clear the filter to see every audit."
            action={
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setQuery('')
                  setFilter('all')
                }}
              >
                Clear filters
              </Button>
            }
          />
        ) : (
          <DocumentTable docs={rows} onDelete={setRemoving} />
        )}
      </Card>

      {removing ? (
        <Notice tone="error" title={`Delete ${removing.name}?`} className="mt-2">
          <div className="flex flex-wrap items-center gap-3 py-1">
            <span className="text-[13px] text-soft">Its findings are removed too. This cannot be undone.</span>
            <Button variant="secondary" size="sm" onClick={() => void remove()}>
              Delete permanently
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setRemoving(null)}>
              Cancel
            </Button>
          </div>
        </Notice>
      ) : null}
    </>
  )
}

/* ------------------------------------------------------------------ */
/* One audit                                                          */
/* ------------------------------------------------------------------ */

function FindingCard({ finding }: { finding: Finding }) {
  const gap = finding.status === 'Warning' && !finding.evidence_quote
  const plan = remediationOf(finding.remediation_plan)
  return (
    <Card tone="plain" className="p-5 sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-[17px] font-medium text-white">{finding.regulation}</h3>
          <p className="mt-0.5 font-mono text-[12px] text-faint">{finding.regulation_id}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusPill status={finding.status} />
          <Badge tone="neutral">{finding.severity}</Badge>
        </div>
      </div>

      <div className="mt-5">
        <Eyebrow tone="muted">Evidence</Eyebrow>
        {finding.evidence_quote ? (
          <blockquote
            className={cx(
              'mt-2 rounded-[16px] bg-white/[0.04] px-4 py-3 text-[14px] leading-relaxed text-soft ring-1 ring-white/[0.08]',
              finding.status === 'Fail' ? 'border-l-2 border-fire-1' : 'border-l-2 border-white/25',
            )}
          >
            “{finding.evidence_quote}”
          </blockquote>
        ) : (
          <p className="mt-2 text-[14px] leading-relaxed text-muted">
            {gap ? 'No problematic wording in this document: the finding is a disclosure gap, not a violation.' : 'No verifiable quote for this finding.'}
          </p>
        )}
      </div>

      {plan ? (
        <RemediationBreakdown plan={plan} />
      ) : (
        <div className="mt-5">
          <Eyebrow tone="muted">Recommended change</Eyebrow>
          <p className="mt-2 text-[14px] leading-relaxed text-soft">{finding.remediation_note}</p>
        </div>
      )}
    </Card>
  )
}

function DocumentView({ id }: { id: string }) {
  const [doc, setDoc] = useState<DocumentDetailView | null>(null)
  const [mode, setMode] = useState<'detail' | 'buyer'>('detail')
  const [error, setError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [downloading, setDownloading] = useState<'full' | 'teaser' | 'pdf' | null>(null)
  const [rerunning, setRerunning] = useState(false)
  const [confirm, setConfirm] = useState(false)

  const load = useCallback(async () => {
    try {
      setDoc((await fetchDocument(id)) as DocumentDetailView)
      setError(null)
    } catch (caught) {
      setError((caught as Error).message)
    }
  }, [id])

  useEffect(() => {
    void load()
  }, [load])

  const running = doc?.status === 'queued' || doc?.status === 'auditing'
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => void load(), 2500)
    return () => window.clearInterval(timer)
  }, [running, load])

  const rerun = async () => {
    setRerunning(true)
    setActionError(null)
    try {
      await reauditDocument(id)
      await load()
    } catch (caught) {
      setActionError((caught as Error).message)
    } finally {
      setRerunning(false)
    }
  }

  const remove = async () => {
    setActionError(null)
    try {
      await deleteDocument(id)
      navigate('/documents')
    } catch (caught) {
      setActionError((caught as Error).message)
    }
  }

  const download = async (kind: 'full' | 'teaser') => {
    if (!doc) return
    setDownloading(kind)
    setActionError(null)
    try {
      await downloadReport(doc.id, kind, doc.name)
    } catch (caught) {
      setActionError((caught as Error).message)
    } finally {
      setDownloading(null)
    }
  }

  const downloadPdf = async () => {
    if (!doc) return
    setDownloading('pdf')
    setActionError(null)
    try {
      await downloadFullReport(doc.id, doc.name)
    } catch (caught) {
      setActionError((caught as Error).message)
    } finally {
      setDownloading(null)
    }
  }

  const back = (
    <Link href="/documents" className="inline-flex min-h-10 items-center gap-1.5 text-[14px] text-muted transition-colors hover:text-white">
      <ArrowLeft className="size-4" aria-hidden /> Documents
    </Link>
  )

  if (error) {
    return (
      <div className="pt-8">
        {back}
        <Notice tone="error" title="Could not load this audit" className="mt-3">
          {error}
        </Notice>
      </div>
    )
  }

  if (!doc) {
    return (
      <div className="pt-10">
        <Loading label="Loading audit…" />
      </div>
    )
  }

  const findings = doc.findings ?? []
  const open = openFindings(findings)
  const passing = findings.filter((finding) => finding.status === 'Pass')
  const outOfScope = findings.filter((finding) => finding.status === 'N/A (Out of Scope)')

  return (
    <>
      <div className={cx('pt-8', mode === 'buyer' && 'no-print')}>{back}</div>

      <div className={cx('mt-2 flex flex-wrap items-start justify-between gap-5 pb-7', mode === 'buyer' && 'no-print')}>
        <div className="min-w-0">
          <h1 className="display max-w-[720px] text-[32px] break-words sm:text-[40px]">{doc.name}</h1>
          <p className="mt-2 text-[13px] text-faint">
            {doc.fileType.toUpperCase()} · {formatBytes(doc.sizeBytes)} · {doc.chars.toLocaleString()} characters read · uploaded{' '}
            {formatWhen(doc.createdAt)}
            {doc.auditedAt ? ` · audited ${formatWhen(doc.auditedAt)}` : ''}
          </p>
          {clauseNote(doc.clauseReport) ? (
            <span className="mt-2 inline-flex items-center gap-1.5 rounded-full bg-white/[0.05] px-2.5 py-1 text-[11.5px] text-faint ring-1 ring-inset ring-white/10">
              <Filter className="size-3" aria-hidden />
              {clauseNote(doc.clauseReport)}
            </span>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatePill doc={doc} />
          <Button variant="secondary" size="sm" loading={rerunning} disabled={running || downloading !== null} onClick={() => void rerun()}>
            <RefreshCw className="size-3.5" aria-hidden />
            Re-audit
          </Button>
          {doc.status === 'ready' ? (
            <>
              <Button
                variant="primary"
                size="sm"
                loading={downloading === 'full'}
                disabled={downloading !== null && downloading !== 'full'}
                onClick={() => void download('full')}
              >
                <Download className="size-3.5" aria-hidden />
                Full report
              </Button>
              <Button
                variant="ghost"
                size="sm"
                loading={downloading === 'teaser'}
                disabled={downloading !== null && downloading !== 'teaser'}
                onClick={() => void download('teaser')}
              >
                Teaser
              </Button>
              <Button
                variant="secondary"
                size="sm"
                loading={downloading === 'pdf'}
                disabled={downloading !== null && downloading !== 'pdf'}
                onClick={() => void downloadPdf()}
              >
                <Download className="size-3.5" aria-hidden />
                Download Full PDF Report
              </Button>
            </>
          ) : null}
          {confirm ? (
            <>
              <Button variant="secondary" size="sm" onClick={() => void remove()}>
                Delete permanently
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setConfirm(false)}>
                Cancel
              </Button>
            </>
          ) : (
            <Button variant="ghost" size="sm" onClick={() => setConfirm(true)}>
              <Trash2 className="size-3.5" aria-hidden />
              Delete
            </Button>
          )}
        </div>
      </div>

      {actionError ? (
        <Notice tone="error" title="That action did not finish" className="mb-3">
          {actionError}
        </Notice>
      ) : null}

      {doc.status === 'error' ? (
        <Notice tone="error" title="This audit failed" className="mb-3">
          {doc.error ?? 'Unknown error.'}
        </Notice>
      ) : null}

      {running ? (
        <Notice tone="info" title="Grading in progress" className="mb-3">
          Seven rubrics, one Groq call. On the free tier this takes about a minute; the page refreshes itself.
        </Notice>
      ) : null}

      {doc.status === 'ready' ? (
        <div className="no-print mb-2 flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex rounded-control bg-white/[0.05] p-1 ring-1 ring-inset ring-white/10">
            {(
              [
                ['detail', 'Audit detail'],
                ['buyer', 'Buyer 1-pager'],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                onClick={() => setMode(value)}
                aria-pressed={mode === value}
                className={cx(
                  'inline-flex h-8 items-center rounded-[8px] px-3 text-[13px] transition-colors',
                  mode === value ? 'bg-white/10 text-white' : 'text-muted hover:text-white',
                )}
              >
                {label}
              </button>
            ))}
          </div>
          {mode === 'buyer' ? (
            <Button variant="secondary" size="sm" onClick={() => window.print()}>
              <Printer className="size-3.5" aria-hidden />
              Print 1-pager
            </Button>
          ) : null}
        </div>
      ) : null}

      {doc.status === 'ready' ? (
        mode === 'buyer' ? (
          <BuyerReadinessSummary doc={doc} clause={doc.clauseReport} />
        ) : (
        <>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
            {[
              { label: 'Fail', value: doc.counts.fail, tone: 'text-fire-2' },
              { label: 'Warning', value: doc.counts.warning, tone: 'text-fire-3' },
              { label: 'Pass', value: doc.counts.pass, tone: 'text-success' },
              { label: 'Out of scope', value: doc.counts.na, tone: 'text-muted' },
            ].map((kpi) => (
              <Card key={kpi.label} tone="plain" className="p-5">
                <div className="text-[13px] text-faint">{kpi.label}</div>
                <div className={cx('display mt-2 text-[32px] tabular-nums', kpi.tone)}>{kpi.value}</div>
              </Card>
            ))}
          </div>

          <Card tone="plain" className="mt-2 p-5">
            <div className="mb-3 flex items-center justify-between text-[13px] text-muted">
              <span>Graded coverage</span>
              <span className="tabular-nums">
                {doc.counts.graded} of {findings.length} in scope
              </span>
            </div>
            <CountBar counts={doc.counts} />
          </Card>

          <h2 className="mt-9 text-[18px] font-medium text-white">Open findings</h2>
          <div className="mt-3 flex flex-col gap-2">
            {open.length === 0 ? (
              <Card tone="plain" className="p-5">
                <div className="flex items-center gap-3 text-[14px] text-soft">
                  <ShieldCheck className="size-5 text-success" aria-hidden />
                  No in-scope gaps. Every applicable rubric passed on this document.
                </div>
              </Card>
            ) : (
              open.map((finding) => <FindingCard key={finding.regulation_id || finding.regulation} finding={finding} />)
            )}
          </div>

          {passing.length > 0 ? (
            <>
              <h2 className="mt-9 text-[18px] font-medium text-white">In scope and passing</h2>
              <div className="mt-3 flex flex-col gap-2">
                {passing.map((finding) => (
                  <Card key={finding.regulation_id || finding.regulation} tone="plain" className="flex flex-wrap items-start justify-between gap-3 p-5">
                    <div className="min-w-0">
                      <p className="text-[15px] text-white">{finding.regulation}</p>
                      <p className="mt-1 text-[14px] leading-relaxed text-muted">{finding.remediation_note}</p>
                    </div>
                    <StatusPill status={finding.status} />
                  </Card>
                ))}
              </div>
            </>
          ) : null}

          {outOfScope.length > 0 ? (
            <>
              <h2 className="mt-9 text-[18px] font-medium text-white">Out of scope</h2>
              <p className="mt-1 text-[13px] text-faint">Checked for applicability and not graded. This is not a finding against the company.</p>
              <div className="mt-3 flex flex-col gap-2">
                {outOfScope.map((finding) => (
                  <Card key={finding.regulation_id || finding.regulation} tone="plain" className="flex flex-wrap items-start justify-between gap-3 p-5">
                    <div className="min-w-0">
                      <p className="text-[15px] text-white">{finding.regulation}</p>
                      <p className="mt-1 text-[14px] leading-relaxed text-muted">{finding.remediation_note}</p>
                    </div>
                    <Badge tone="neutral">N/A</Badge>
                  </Card>
                ))}
              </div>
            </>
          ) : null}
          </>
        )
      ) : null}
    </>
  )
}

/* ------------------------------------------------------------------ */
/* Shell                                                              */
/* ------------------------------------------------------------------ */

const TABS: { label: string; href: string; step?: string }[] = [
  { label: 'Overview', href: '/' },
  { label: 'Footprint', href: '/audit', step: '1' },
  { label: 'Red-team', href: '/redteam', step: '2' },
  { label: 'Artifacts', href: '/artifacts', step: '3' },
  { label: 'Documents', href: '/documents' },
  { label: 'Monitoring', href: '/monitoring' },
  { label: 'Console', href: '/console' },
]

export type WorkspaceView =
  | 'overview'
  | 'library'
  | 'document'
  | 'brief'
  | 'footprint'
  | 'diff'
  | 'redteam'
  | 'redteamRun'
  | 'artifacts'
  | 'artifact'
  | 'monitoring'
  | 'console'
  | 'notFound'

export function Workspace({ view }: { view: WorkspaceView }) {
  const { path } = useLocation()
  const id = path.split('/').filter(Boolean)[1] ?? ''
  const active =
    view === 'library' || view === 'document'
      ? '/documents'
      : view === 'footprint' || view === 'diff'
        ? '/audit'
        : view === 'redteam' || view === 'redteamRun'
          ? '/redteam'
          : view === 'artifacts' || view === 'artifact'
            ? '/artifacts'
            : view === 'monitoring'
              ? '/monitoring'
              : view === 'console'
                ? '/console'
                : '/'

  return (
    <div className="app-shell min-h-screen bg-bg">
      <header className="no-print sticky top-0 z-40 border-b border-line bg-bg/85 backdrop-blur-xl">
        <div className="mx-auto max-w-[1280px] px-5 sm:px-8">
          <div className="flex h-16 items-center justify-between gap-4">
            <div className="flex min-w-0 items-center gap-4">
              <Link href="/" aria-label="Soteria overview" className="rounded-[8px]">
                <SoteriaLogo />
              </Link>
              <span className="hidden border-l border-line pl-4 text-[13px] text-faint lg:inline">compliance workspace</span>
            </div>

            <div className="flex items-center gap-3">
              <nav aria-label="Workspace" className="hidden items-center lg:flex">
                {TABS.map((tab) => (
                  <Link
                    key={tab.href}
                    href={tab.href}
                    aria-current={active === tab.href ? 'page' : undefined}
                    className={cx(
                      'relative inline-flex h-9 items-center gap-2 px-3 text-[14px] transition-colors',
                      active === tab.href ? 'text-fg' : 'text-muted hover:text-fg',
                    )}
                  >
                    {tab.step ? <span className="font-mono text-[10.5px] tabular-nums text-brass-text">{tab.step}</span> : null}
                    {tab.label}
                    <span
                      aria-hidden
                      className={cx(
                        'absolute inset-x-3 -bottom-[13px] h-[2px] bg-verdigris-text transition-opacity',
                        active === tab.href ? 'opacity-100' : 'opacity-0',
                      )}
                    />
                  </Link>
                ))}
              </nav>
              <Link href="/audit" className={buttonClass('primary', 'sm')}>
                New audit
              </Link>
            </div>
          </div>

          {/* The same destinations stay reachable below the lg breakpoint. */}
          <nav
            aria-label="Workspace"
            className="-mx-5 overflow-x-auto border-t border-line px-5 sm:-mx-8 sm:px-8 lg:hidden"
          >
            <ul className="flex w-max items-center gap-1 py-2">
              {TABS.map((tab) => (
                <li key={tab.href}>
                  <Link
                    href={tab.href}
                    aria-current={active === tab.href ? 'page' : undefined}
                    className={cx(
                      'inline-flex h-9 items-center gap-2 whitespace-nowrap rounded-control px-3 text-[13.5px] transition-colors',
                      active === tab.href ? 'bg-ice text-[#0c1512]' : 'text-muted hover:bg-white/[0.05] hover:text-fg',
                    )}
                  >
                    {tab.step ? (
                      <span
                        className={cx(
                          'font-mono text-[10.5px] tabular-nums',
                          active === tab.href ? 'text-[#5b4520]' : 'text-brass-text',
                        )}
                      >
                        {tab.step}
                      </span>
                    ) : null}
                    {tab.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-[1280px] px-5 pb-20 sm:px-8">
        {view === 'overview' ? (
          <Overview />
        ) : view === 'library' ? (
          <Library />
        ) : view === 'brief' ? (
          <BriefReport id={id} />
        ) : view === 'footprint' ? (
          <FootprintAudit />
        ) : view === 'diff' ? (
          <DiffReport id={id} />
        ) : view === 'redteam' ? (
          <RedTeamLab />
        ) : view === 'redteamRun' ? (
          <RedTeamReport id={id} />
        ) : view === 'artifacts' ? (
          <ArtifactsPage />
        ) : view === 'artifact' ? (
          <ArtifactsPage artifactId={id} />
        ) : view === 'monitoring' ? (
          <Monitoring />
        ) : view === 'console' ? (
          <Console />
        ) : view === 'notFound' ? (
          <NotFound />
        ) : (
          <DocumentView id={id} />
        )}
      </main>

      <footer className="no-print border-t border-line">
        <div className="mx-auto max-w-[1280px] px-5 py-9 sm:px-8">
          <div className="flex flex-col gap-6 sm:flex-row sm:items-start sm:justify-between">
            <div>
              <SoteriaLogo className="opacity-90" />
              <p className="mt-2.5 max-w-[300px] text-[13px] leading-relaxed text-faint">
                Technical AI risk assessment. Findings quote the supplied text; nothing here is legal advice.
              </p>
            </div>
            <div className="sm:max-w-[440px] sm:text-right">
              <p className="font-mono text-[11px] text-muted">Seven rubrics in this build</p>
              <p className="mt-1.5 text-[13px] leading-relaxed text-faint">
                FTC §5, California ADMT, Colorado SB 26-189, Texas TRAIGA, NYC Local Law 144, Illinois HB 3773, India
                DPDP
              </p>
            </div>
          </div>
        </div>
      </footer>
    </div>
  )
}
