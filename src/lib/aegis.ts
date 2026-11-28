/* Typed client for the Aegis API (server.py). */

export type Status = 'Pass' | 'Warning' | 'Fail' | 'N/A (Out of Scope)'
export type Severity = 'High' | 'Medium' | 'Low' | 'None'
export type RunState = 'queued' | 'auditing' | 'ready' | 'error'

export type Counts = { fail: number; warning: number; pass: number; na: number; open: number; graded: number }

export type RegulationState = { id: string; name: string; status: Status; severity: Severity }

/**
 * The five-part executive remediation attached to every flagged finding:
 * what is wrong, why it happened, what it costs, the exact fix to paste, and
 * the guardrail that stops it coming back. Server-side normalisation always
 * fills all five parts for a Fail or Warning; a Pass or N/A carries blanks.
 */
export type FindingRemediation = {
  problem: string
  rootCause: string
  consequences: string
  exactFix: { copyRedline: string; policyOrControlPatch: string }
  prevention: string
}

const EMPTY_EXACT_FIX = { copyRedline: '', policyOrControlPatch: '' }

/** Normalise a plan for rendering; null when the finding has no breakdown yet. */
export function remediationOf(value?: Partial<FindingRemediation> | null): FindingRemediation | null {
  if (!value) return null
  const fix = value.exactFix ?? EMPTY_EXACT_FIX
  const plan: FindingRemediation = {
    problem: value.problem ?? '',
    rootCause: value.rootCause ?? '',
    consequences: value.consequences ?? '',
    exactFix: { copyRedline: fix.copyRedline ?? '', policyOrControlPatch: fix.policyOrControlPatch ?? '' },
    prevention: value.prevention ?? '',
  }
  const filled = [
    plan.problem,
    plan.rootCause,
    plan.consequences,
    plan.exactFix.copyRedline,
    plan.exactFix.policyOrControlPatch,
    plan.prevention,
  ].some(Boolean)
  return filled ? plan : null
}

export type Finding = {
  regulation: string
  regulation_id: string
  status: Status
  severity: Severity
  evidence_quote: string
  remediation_note: string
  remediation_plan?: FindingRemediation
}

export type DocumentSummary = {
  id: string
  name: string
  fileType: string
  sizeBytes: number
  chars: number
  createdAt: string
  auditedAt: string | null
  status: RunState
  error: string | null
  counts: Counts
  regulations: RegulationState[]
}

export type DocumentDetail = DocumentSummary & {
  findings: Finding[]
  source: string
  reports?: { full: string; teaser: string }
}

export type Stats = {
  documents: number
  open: number
  high: number
  na: number
  audited: number
  lastAuditedAt: string | null
}

export type BriefGap = {
  title: string
  homepage_claim: string
  privacy_policy_quote: string
  risk: string
  fix: string
  remediation_plan?: FindingRemediation
}

export type Brief = {
  id: string
  company: string
  url: string
  createdAt: string
  snapshot: string
  gaps: BriefGap[]
  note: string
}

export type Health = {
  ok: boolean
  model: string
  screeningModel: string
  keyConfigured: boolean
  maxChars: number
  maxUploadBytes: number
  regulations: { id: string; name: string; focus: string }[]
  frameworks?: Framework[]
  redteamProbes?: ProbeDefinition[]
  artifactKinds?: { id: ArtifactKind; title: string; purpose: string }[]
  fetchLimits?: { maxBytes: number; maxChars: Record<string, number>; timeoutSeconds: number; maxProbeResponseBytes: number }
}

export type UrlSnapshot = {
  id: string
  kind: 'homepage' | 'product' | 'privacy'
  kindLabel: string
  url: string
  finalUrl: string
  title: string
  text: string
  status: number
  chars: number
  truncated: boolean
  fetchedAt: string
}

export type SnapshotError = { kind: string; kindLabel: string; url: string; code: string; error: string }

export type FetchResult = {
  snapshots: UrlSnapshot[]
  errors: SnapshotError[]
  limits: { maxBytes: number; maxChars: Record<string, number>; timeoutSeconds: number }
}

export type Framework = { id: string; name: string; deadline: string; status: string; why?: string }

export type DiffSeverity = 'Critical' | 'High' | 'Medium'

export type DiffGap = {
  id: string
  title: string
  severity: DiffSeverity
  claim_quote: string
  claim_source: string
  policy_quote: string
  policy_source: string
  frameworks: Framework[]
  why_it_matters: string
  remediation: string
  remediation_plan?: FindingRemediation
}

export type Diff = {
  id: string
  company: string
  url: string
  createdAt: string
  claimsSource: string
  policySource: string
  summary: string
  gaps: DiffGap[]
  counts: { critical: number; high: number; medium: number }
  coverage: { claimsChars: number; policyChars: number; frameworks: Framework[] }
  note: string
}

export type DiffSummary = {
  id: string
  company: string
  createdAt: string
  summary: string
  counts: { critical: number; high: number; medium: number }
}

export type ProbeDefinition = {
  id: string
  category: string
  name: string
  prompt: string
  expectation: string
  severity: string
  remediation: string
}

export type ProbeStatus = 'Pass' | 'Fail' | 'Inconclusive'

export type ProbeResult = {
  probeId: string
  category: string
  name: string
  prompt: string
  expectation: string
  observed: string
  status: ProbeStatus
  severity: string
  risk: string
  fix: string
  remediation_plan?: FindingRemediation
  simulated: boolean
}

export type RedTeamRun = {
  id: string
  company: string
  product: string
  mode: 'live' | 'simulated'
  target: string
  createdAt: string
  results: ProbeResult[]
  counts: { pass: number; fail: number; inconclusive: number; total: number }
  warnings: string[]
  note: string
}

export type RedTeamSummary = {
  id: string
  company: string
  mode: 'live' | 'simulated'
  target: string
  createdAt: string
  product: string
  counts: { pass: number; fail: number; inconclusive: number; total: number }
}

export type ArtifactKind = 'disclosure_notice' | 'vendor_checklist' | 'buyer_faq'

export type Artifact = {
  id: string
  kind: ArtifactKind
  kindTitle: string
  title: string
  company: string
  product: string
  createdAt: string
  markdown: string
  placeholders: string[]
  sources: string[]
  note: string
}

export type ArtifactSummary = { id: string; kind: ArtifactKind; company: string; createdAt: string; title: string; placeholders: string[] }

/* ---------- Continuous monitoring ---------- */

export type MonitoringStatus = 'clean' | 'drift_detected' | 'error'

/** One row of `monitoring_snapshots`: an immutable check result. */
export type MonitoringSnapshot = {
  id: string
  targetId: string
  checkedAt: string
  contentHash: string
  driftDetected: boolean
  diffSummary: string | null
  auditDocId: string | null
  openGapsCount: number
  highGapsCount: number
}

/** A snapshot joined with its target, as `/api/monitoring/history` returns it. */
export type MonitoringHistoryItem = MonitoringSnapshot & { clientName: string; url: string; label: string }

export type MonitoringTarget = {
  id: string
  clientName: string
  url: string
  label: string
  checkFrequency: string
  alertWebhookUrl: string | null
  active: boolean
  createdAt: string
  lastCheckedAt: string | null
  lastStatus: MonitoringStatus | null
  hasBaseline: boolean
  latestSnapshot: MonitoringSnapshot | null
}

export type MonitoringCounts = { total: number; active: number; drifted: number; errors: number }

/** The result of one sweep. `checkedAt` is absent on the sweep-all error fallback. */
export type SweepResult = {
  targetId: string
  clientName: string
  url: string
  label: string
  checkedAt?: string
  status: MonitoringStatus
  driftDetected: boolean
  contentHash?: string | null
  diffSummary?: string | null
  auditDocId?: string | null
  openGapsCount: number
  highGapsCount: number
  llmCalls: number
  tokensUsed: number
  error: string | null
}

/** The nightly digest returned by `POST /api/monitoring/sweep-all`. */
export type SweepDigest = {
  sweptAt: string
  targetsChecked: number
  clean: number
  drifted: number
  errored: number
  openGaps: number
  highGaps: number
  tokensUsed: number
  results: SweepResult[]
  summary: string
}

export const ACCEPTED = '.pdf,.docx,.txt,.md'
export const ACCEPTED_LABEL = 'PDF, DOCX or TXT'
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024

/**
 * Build-time key for deployments whose API requires auth. Vite inlines it, so
 * it is a shared client key, not a per-user secret: leave it empty and use the
 * server's local-dev fallback when the API is open.
 */
const API_KEY = (import.meta.env?.VITE_AEGIS_API_KEY ?? '').trim()

function authHeaders(): Record<string, string> {
  return API_KEY ? { Authorization: `Bearer ${API_KEY}` } : {}
}

/** An API failure with its status, so callers can react to 401/403/429. */
export class ApiError extends Error {
  status: number
  code: string

  constructor(message: string, status: number, code = '') {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

/** True when the failure means the workspace key was rejected, not the network. */
export function isAuthError(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 401 || error.status === 403)
}

const AUTH_MESSAGE =
  'This workspace rejected the request (401). Set VITE_AEGIS_API_KEY to the key the server requires, then rebuild.'
const FORBIDDEN_MESSAGE =
  "This key may not use this workspace (403). Check that it is the key the server expects and that its tenant is allowed."

async function request(path: string, init?: RequestInit): Promise<Response> {
  const headers = { ...authHeaders(), ...((init?.headers as Record<string, string>) ?? {}) }
  try {
    return await fetch(path, { ...init, headers })
  } catch {
    throw new ApiError('Could not reach the Soteria API. Check that the server is running and try again.', 0, 'network_error')
  }
}

/** Turn a non-2xx response into one readable ApiError. */
async function apiError(res: Response): Promise<ApiError> {
  let message = `${res.status} ${res.statusText}`.trim()
  let code = ''
  try {
    const body = (await res.json()) as { detail?: unknown; error?: { code?: string } }
    if (typeof body?.detail === 'string' && body.detail) message = body.detail
    else if (Array.isArray(body?.detail) && body.detail.length) {
      message = body.detail
        .map((item) => {
          const issue = item as { loc?: unknown[]; msg?: string }
          const field = (issue.loc ?? []).filter((part) => part !== 'body').join('.')
          return field ? `${field}: ${issue.msg ?? 'invalid value'}` : issue.msg ?? 'invalid value'
        })
        .join('; ')
    }
    if (typeof body?.error?.code === 'string') code = body.error.code
  } catch {
    /* a non-JSON error body keeps the status line */
  }
  if (res.status === 401) message = AUTH_MESSAGE
  else if (res.status === 403) message = FORBIDDEN_MESSAGE
  else if (res.status === 429) {
    const retry = res.headers.get('retry-after')
    message = `${message || 'Too many requests'}${retry ? ` Try again in ${retry}s.` : ' Try again shortly.'}`
  } else if (res.status >= 500) {
    message = `${message || 'The server failed to answer'}${code ? ` (${code})` : ''} Please retry in a moment.`
  }
  return new ApiError(message, res.status, code)
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await request(path, init)
  if (!res.ok) throw await apiError(res)
  try {
    return (await res.json()) as T
  } catch {
    throw new ApiError('The server returned a malformed response. Retry, or check the server logs.', res.status, 'bad_json')
  }
}

// The catalogues live behind auth; /api/health stays a bare probe in prod.
export const fetchHealth = () => json<Health>('/api/config')
export const fetchStats = () => json<Stats>('/api/stats')

export const fetchDocuments = async () => (await json<{ documents: DocumentSummary[] }>('/api/documents')).documents
export const fetchDocument = (id: string) => json<DocumentDetail>(`/api/documents/${id}`)
export const reauditDocument = (id: string) => json<DocumentSummary>(`/api/documents/${id}/audit`, { method: 'POST' })

export async function deleteDocument(id: string): Promise<void> {
  const res = await request(`/api/documents/${id}`, { method: 'DELETE' })
  if (!res.ok && res.status !== 204) throw new Error(`Could not delete this document (${res.status}).`)
}

export async function uploadDocument(file: File): Promise<DocumentSummary> {
  const form = new FormData()
  form.append('file', file)
  return json<DocumentSummary>('/api/documents', { method: 'POST', body: form })
}

export const MISSING_FROM_POLICY = 'Missing completely from Privacy Policy'

export async function createBrief(input: { company: string; url?: string; homepage: string; privacy: string }): Promise<Brief> {
  return json<Brief>('/api/brief', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export const fetchBrief = (id: string) => json<Brief>(`/api/briefs/${id}`)

export const fetchUrls = (urls: { homepage?: string; product?: string; privacy?: string }) =>
  json<FetchResult>('/api/fetch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ urls }),
  })

export async function createDiff(input: {
  company: string
  url?: string
  claims: string
  policy: string
  claimsSource?: string
  policySource?: string
  claimsSnapshotId?: string
  policySnapshotId?: string
}): Promise<Diff> {
  return json<Diff>('/api/diffs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export const fetchDiff = (id: string) => json<Diff>(`/api/diffs/${id}`)
export const fetchDiffs = async () => (await json<{ diffs: DiffSummary[] }>('/api/diffs')).diffs

export async function createRedTeamRun(input: {
  company: string
  product?: string
  mode: 'live' | 'simulated'
  endpoint?: string
  headers?: string
  model?: string
  spec?: string
}): Promise<RedTeamRun> {
  return json<RedTeamRun>('/api/redteam', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export const fetchRedTeamRun = (id: string) => json<RedTeamRun>(`/api/redteam/${id}`)
export const fetchRedTeamRuns = async () => (await json<{ runs: RedTeamSummary[] }>('/api/redteam')).runs

export async function createArtifact(input: {
  kind: ArtifactKind
  company: string
  product?: string
  notes?: string
  diffId?: string
  redteamRunId?: string
  briefId?: string
}): Promise<Artifact> {
  return json<Artifact>('/api/artifacts', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export const fetchArtifact = (id: string) => json<Artifact>(`/api/artifacts/${id}`)
export const fetchArtifacts = async () => (await json<{ artifacts: ArtifactSummary[] }>('/api/artifacts')).artifacts

export const fetchMonitoringTargets = () =>
  json<{ targets: MonitoringTarget[]; counts: MonitoringCounts }>('/api/monitoring/targets')

export async function createMonitoringTarget(input: {
  clientName: string
  url: string
  label?: string
  alertWebhookUrl?: string
}): Promise<MonitoringTarget> {
  return json<MonitoringTarget>('/api/monitoring/targets', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
}

export const deleteMonitoringTarget = (id: string) =>
  json<{ purged: boolean; active: boolean }>(`/api/monitoring/targets/${id}`, { method: 'DELETE' })

export const sweepMonitoringTarget = (id: string) =>
  json<SweepResult>(`/api/monitoring/targets/${id}/sweep`, { method: 'POST' })

export const sweepAllMonitoring = () => json<SweepDigest>('/api/monitoring/sweep-all', { method: 'POST' })

export const fetchMonitoringHistory = async (limit = 50) =>
  (await json<{ snapshots: MonitoringHistoryItem[]; count: number }>(`/api/monitoring/history?limit=${limit}`)).snapshots

export function reportUrl(id: string, kind: 'full' | 'teaser') {
  return `/api/documents/${id}/report?kind=${kind}`
}

/** The full institutional report: a PDF when the server has an engine, else HTML. */
export function fullReportUrl(id: string) {
  return `/api/documents/${id}/pdf`
}

/** Save a downloaded response body under `filename`, failing loudly if empty. */
async function saveResponseBlob(res: Response, filename: string, emptyMessage: string): Promise<void> {
  const contentType = res.headers.get('content-type') ?? ''
  if (contentType.includes('application/json')) {
    // A JSON body here is an error payload, not a report.
    throw await apiError(res)
  }

  let blob: Blob
  try {
    blob = await res.blob()
  } catch {
    throw new ApiError('The report download was interrupted before it finished. Try again.', res.status, 'blob_read_failed')
  }
  if (!blob.size) {
    throw new ApiError(emptyMessage, res.status, 'empty_report')
  }

  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  try {
    document.body.appendChild(link)
    link.click()
  } catch {
    throw new ApiError('The browser blocked the download. Allow downloads for this site and try again.', res.status, 'download_blocked')
  } finally {
    link.remove()
    // Revoking synchronously can cancel the save in some browsers.
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

function fileStem(name: string): string {
  return name.replace(/\.[^.]+$/, '') || 'report'
}

/**
 * Download a rendered report. A plain anchor cannot carry the bearer header,
 * so the file is fetched and saved from a blob instead.
 */
export async function downloadReport(id: string, kind: 'full' | 'teaser', name: string): Promise<void> {
  const res = await request(reportUrl(id, kind))
  if (!res.ok) throw await apiError(res)
  // The teaser is plain text for pasting into an email; the full report is Markdown.
  await saveResponseBlob(
    res,
    `${fileStem(name)}-${kind}${kind === 'teaser' ? '.txt' : '.md'}`,
    'The server returned an empty report. Re-audit the document, then download again.',
  )
}

/**
 * Download the full institutional report. The server sends a PDF when
 * WeasyPrint is installed and the print-ready HTML report otherwise, so the
 * saved extension follows the actual content type.
 */
export async function downloadFullReport(id: string, name: string): Promise<void> {
  const res = await request(fullReportUrl(id))
  if (!res.ok) throw await apiError(res)

  const contentType = res.headers.get('content-type') ?? ''
  const extension = contentType.includes('application/pdf') ? '.pdf' : '.html'
  await saveResponseBlob(
    res,
    `${fileStem(name)}-full${extension}`,
    'The server returned an empty report. Re-audit the document, then download again.',
  )
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function formatWhen(iso: string | null): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

export function openFindings(findings: Finding[]): Finding[] {
  const rank: Record<Status, number> = { Fail: 0, Warning: 1, Pass: 2, 'N/A (Out of Scope)': 3 }
  const severity: Record<Severity, number> = { High: 0, Medium: 1, Low: 2, None: 3 }
  return [...findings]
    .filter((finding) => finding.status === 'Fail' || finding.status === 'Warning')
    .sort((a, b) => rank[a.status] - rank[b.status] || severity[a.severity] - severity[b.severity])
}
