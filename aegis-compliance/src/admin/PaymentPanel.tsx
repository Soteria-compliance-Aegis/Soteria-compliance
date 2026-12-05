import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'

import { checkout } from '../lib/checkout'
import { cx } from '../lib/cx'
import { cancelPayment, createPayment, fetchPayments, refreshPayment, whenShort } from '../lib/portal'
import type { Lead, Payment, PaymentList, PaymentStatus } from '../lib/portal'

const STATUS_STYLE: Record<PaymentStatus, string> = {
  created: 'bg-warn/15 text-warn ring-warn/30',
  paid: 'bg-pass/15 text-pass ring-pass/30',
  expired: 'bg-black/[0.05] text-faint ring-black/10',
  cancelled: 'bg-black/[0.05] text-faint ring-black/10',
}

const field = 'h-11 w-full rounded-field bg-raised px-3 text-[14.5px] outline-none ring-1 ring-inset ring-line-strong focus:ring-2 focus:ring-ink'
const small = 'h-8 rounded-control px-3 text-[12.5px] ring-1 ring-inset ring-line-strong hover:bg-black/[0.05] disabled:opacity-40'

export const money = (minor: number, currency: string) =>
  new Intl.NumberFormat(currency === 'INR' ? 'en-IN' : 'en-US', { style: 'currency', currency }).format(minor / 100)

export function usePayments(leadId?: number | string) {
  const [data, setData] = useState<PaymentList | null>(null)
  const [error, setError] = useState<string | null>(null)
  const reload = useCallback(
    () => fetchPayments(leadId).then((r) => (setData(r), setError(null))).catch((e) => setError((e as Error).message)),
    [leadId],
  )
  useEffect(() => void reload(), [reload])
  return { data, error, reload }
}

export function SetupNotice({ data }: { data: PaymentList }) {
  const text = !data.mode
    ? 'Razorpay is not connected. Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET on the server.'
    : [
        data.mode === 'test' ? 'Test mode: no real money moves.' : '',
        data.webhook_configured ? '' : 'No webhook secret set, so use Refresh to update statuses.',
      ].filter(Boolean).join(' ')
  return text ? <p className="rounded-2xl bg-warn/15 px-4 py-3 text-[13.5px] text-warn">{text}</p> : null
}

export function PaymentForm({ lead, onCreated }: { lead?: Lead; onCreated: () => void }) {
  const empty = { name: lead?.name ?? '', email: lead?.email ?? '', description: '', amount: '', currency: 'USD' as 'USD' | 'INR', sendEmail: false }
  const [form, setForm] = useState(empty)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const set = (patch: Partial<typeof empty>) => setForm((f) => ({ ...f, ...patch }))

  async function submit(e: FormEvent) {
    e.preventDefault()
    const total = `${form.currency} ${form.amount}`
    if (!window.confirm(`Create a payment link for ${total} to ${form.email}?`)) return
    setBusy(true)
    setError(null)
    try {
      await createPayment({
        lead_id: lead?.id,
        customer_name: form.name,
        customer_email: form.email,
        description: form.description,
        currency: form.currency,
        amount: form.amount,
        send_email: form.sendEmail,
      })
      setForm(empty)
      onCreated()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function payNow(el: HTMLFormElement | null) {
    if (!el?.reportValidity()) return
    setBusy(true)
    setError(null)
    try {
      const outcome = await checkout({
        amount: Math.round(Number(form.amount) * 100),
        currency: form.currency,
        description: form.description.trim(),
        customer_name: form.name.trim(),
        customer_email: form.email.trim(),
      })
      if (outcome === 'paid') setForm(empty)
      else setError('Checkout closed. No payment was confirmed.')
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
      onCreated()
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="grid gap-3">
      {lead ? null : (
        <div className="grid gap-3 sm:grid-cols-2">
          <input required maxLength={120} value={form.name} onChange={(e) => set({ name: e.target.value })} placeholder="Client name" aria-label="Client name" className={field} />
          <input required type="email" maxLength={254} value={form.email} onChange={(e) => set({ email: e.target.value })} placeholder="Client email" aria-label="Client email" className={field} />
        </div>
      )}
      <input required maxLength={500} value={form.description} onChange={(e) => set({ description: e.target.value })} placeholder="What it is for, e.g. Core audit" aria-label="Description" className={field} />
      <div className="grid grid-cols-[96px_1fr] gap-3">
        <select value={form.currency} onChange={(e) => set({ currency: e.target.value as 'USD' | 'INR' })} aria-label="Currency" className={field}>
          <option>USD</option>
          <option>INR</option>
        </select>
        <input required type="number" min="1" max="1000000" step="0.01" inputMode="decimal" value={form.amount} onChange={(e) => set({ amount: e.target.value })} placeholder="Amount" aria-label="Amount" className={field} />
      </div>
      <label className="flex items-center gap-2 text-[13.5px] text-soft">
        <input type="checkbox" checked={form.sendEmail} onChange={(e) => set({ sendEmail: e.target.checked })} />
        Have Razorpay email the link to the client
      </label>
      <button type="submit" disabled={busy} className="h-10 justify-self-start rounded-control bg-ink px-5 text-[14px] font-medium text-cream hover:bg-plasma hover:text-ink disabled:opacity-40">
        {busy ? 'Working…' : 'Create payment link'}
      </button>
      <button type="button" disabled={busy} onClick={(e) => void payNow(e.currentTarget.form)} className="h-10 justify-self-start rounded-control px-5 text-[14px] font-medium ring-1 ring-inset ring-line-strong hover:bg-black/[0.05] disabled:opacity-40">
        Pay now on this screen
      </button>
      {error ? <p role="alert" className="text-[14px] text-fail">{error}</p> : null}
    </form>
  )
}

export function PaymentRow({ p, onChanged }: { p: Payment; onChanged: () => void }) {
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)

  async function run(action: (id: Payment['id']) => Promise<unknown>) {
    setBusy(true)
    setNote(null)
    try {
      await action(p.id)
      onChanged()
    } catch (e) {
      setNote((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="rounded-2xl bg-surface p-4 ring-1 ring-line">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[17px] font-semibold tracking-[-0.02em]">{money(p.amount, p.currency)}</span>
        <span className={cx('rounded-control px-2.5 py-1 font-mono text-[10.5px] uppercase tracking-[0.08em] ring-1 ring-inset', STATUS_STYLE[p.status])}>
          {p.status === 'created' ? (p.short_url ? 'awaiting payment' : 'checkout not completed') : p.status}{p.mode === 'test' ? ' · test' : ''}
        </span>
      </div>
      <p className="mt-1 text-[14px] text-soft">{p.description}</p>
      <p className="mt-1 break-all font-mono text-[11px] text-faint">{p.customer_name} · {p.customer_email} · {whenShort(p.created_at)}</p>
      {p.status === 'created' && p.short_url ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className={small} onClick={() => void navigator.clipboard.writeText(p.short_url).then(() => setNote('Link copied.'), () => setNote(p.short_url))}>Copy link</button>
          <a href={p.short_url} target="_blank" rel="noreferrer" className={cx(small, 'inline-flex items-center')}>Open</a>
          <button type="button" className={small} disabled={busy} onClick={() => void run(refreshPayment)}>Refresh</button>
          <button type="button" className={cx(small, 'text-fail')} disabled={busy} onClick={() => window.confirm('Cancel this payment link?') && void run(cancelPayment)}>Cancel</button>
        </div>
      ) : null}
      {note ? <p role="status" className="mt-2 break-all text-[13px] text-muted">{note}</p> : null}
    </li>
  )
}

export function PaymentPanel({ lead }: { lead: Lead }) {
  const { data, error, reload } = usePayments(lead.id)
  return (
    <div className="space-y-3">
      <h3 className="text-[15px] font-semibold">Payments</h3>
      {error ? <p role="alert" className="text-[14px] text-fail">{error}</p> : null}
      {data ? <SetupNotice data={data} /> : null}
      {data?.payments.length ? <ul className="space-y-3">{data.payments.map((p) => <PaymentRow key={p.id} p={p} onChanged={() => void reload()} />)}</ul> : null}
      {data?.mode ? <PaymentForm lead={lead} onCreated={() => void reload()} /> : null}
    </div>
  )
}
