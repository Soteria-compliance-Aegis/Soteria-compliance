import { PageTitle } from './AdminShell'
import { PaymentForm, PaymentRow, SetupNotice, usePayments } from './PaymentPanel'

export function Payments() {
  const { data, error, reload } = usePayments()
  return (
    <>
      <PageTitle eyebrow="Razorpay" title="Payments" />
      <div className="grid gap-6 px-5 pb-12 sm:px-8 xl:grid-cols-[1fr_420px]">
        <section className="space-y-3">
          {error ? <p role="alert" className="text-[14px] text-fail">{error}</p> : null}
          {data ? <SetupNotice data={data} /> : <div className="h-40 animate-pulse rounded-2xl bg-black/5" />}
          {data && data.payments.length === 0 ? (
            <p className="rounded-2xl bg-surface px-6 py-12 text-center text-[14px] text-muted ring-1 ring-line">No payment links yet.</p>
          ) : null}
          <ul className="space-y-3">{data?.payments.map((p) => <PaymentRow key={p.id} p={p} onChanged={() => void reload()} />)}</ul>
        </section>
        {data?.mode ? (
          <section className="self-start rounded-[24px] bg-surface p-5 ring-1 ring-line xl:order-last">
            <h2 className="mb-4 text-[17px] font-semibold tracking-[-0.02em]">New payment link</h2>
            <PaymentForm onCreated={() => void reload()} />
          </section>
        ) : null}
      </div>
    </>
  )
}
