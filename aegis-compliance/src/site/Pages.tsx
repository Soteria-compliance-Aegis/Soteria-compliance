import { ArrowLeft, ArrowRight, ArrowUpRight, Check } from 'lucide-react'
import type { ReactNode } from 'react'

import { cx } from '../lib/cx'
import { Link } from '../lib/router'
import { Reveal } from '../lib/useReveal'
import { CONTACT, FRAMEWORKS, POSTS, SAMPLE, SECURITY, SITE, TEAM } from './content'
import { RequestSection } from './Home'

function PageHead({ eyebrow, title, body, children }: { eyebrow: string; title: ReactNode; body?: string; children?: ReactNode }) {
  return (
    <section className="relative overflow-hidden pt-32 sm:pt-40">
      <div aria-hidden className="grid-lines pointer-events-none absolute inset-0 mx-auto max-w-[1240px]" />
      <div className="relative mx-auto max-w-[1240px] px-5 pb-16 sm:px-8 sm:pb-24">
        <p className="eyebrow-mono text-faint">{eyebrow}</p>
        <h1 className="site-display mt-5 max-w-[980px] text-[clamp(44px,8vw,112px)]">{title}</h1>
        {body ? <p className="mt-7 max-w-[620px] text-[18px] leading-relaxed text-soft">{body}</p> : null}
        {children}
      </div>
    </section>
  )
}

const STATUS: Record<string, string> = {
  Fail: 'bg-fail/12 text-fail ring-fail/30',
  Warning: 'bg-warn/12 text-warn ring-warn/30',
  Pass: 'bg-pass/12 text-pass ring-pass/30',
  'N/A (Out of Scope)': 'bg-black/[0.06] text-muted ring-black/15',
}

function Pill({ status }: { status: string }) {
  return (
    <span className={cx('inline-flex items-center rounded-control px-2.5 py-1 font-mono text-[10.5px] uppercase tracking-[0.08em] ring-1 ring-inset', STATUS[status])}>
      {status === 'N/A (Out of Scope)' ? 'Out of scope' : status}
    </span>
  )
}

/* ------------------------------------------------------------ frameworks */

export function FrameworksIndex() {
  return (
    <>
      <PageHead
        eyebrow="Frameworks"
        title="Seven rubrics. One reading of your text."
        body="Applicability is decided before grading, so a consumer privacy notice is never failed for missing a hiring-bias audit. Dates are checked by a person against the source before every client report."
      />
      <section className="mx-auto max-w-[1240px] px-5 pb-28 sm:px-8">
        <ul className="divide-y divide-line-strong border-y border-line-strong">
          {FRAMEWORKS.map((f, i) => (
            <Reveal as="li" key={f.slug} delay={i * 0.04}>
              <Link href={`/frameworks/${f.slug}`} className="group grid items-center gap-3 py-7 md:grid-cols-[1.2fr_1.5fr_auto] md:gap-8">
                <div>
                  <h2 className="text-[26px] font-semibold tracking-[-0.03em] transition-colors group-hover:text-plasma-text">{f.name}</h2>
                  <p className="mt-1 font-mono text-[12px] text-faint">{f.jurisdiction} · {f.date}</p>
                </div>
                <p className="max-w-[520px] text-[15px] leading-relaxed text-muted">{f.summary}</p>
                <span className="inline-flex items-center gap-3">
                  <span className={cx('eyebrow-mono rounded-control px-2.5 py-1 ring-1 ring-inset', f.status === 'In force' ? 'text-pass ring-pass/30' : 'text-warn ring-warn/30')}>{f.status}</span>
                  <ArrowUpRight className="size-5 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" aria-hidden />
                </span>
              </Link>
            </Reveal>
          ))}
        </ul>
      </section>
      <RequestSection />
    </>
  )
}

export function FrameworkDetail({ slug }: { slug: string }) {
  const idx = FRAMEWORKS.findIndex((f) => f.slug === slug)
  const f = FRAMEWORKS[idx]
  if (!f) return <NotFoundPage />
  const next = FRAMEWORKS[(idx + 1) % FRAMEWORKS.length]
  return (
    <>
      <PageHead eyebrow={`${f.jurisdiction} · ${f.status} · ${f.date}`} title={f.name} body={f.summary}>
        <Link href="/frameworks" className="mt-8 inline-flex items-center gap-2 text-[14px] text-muted hover:text-fg">
          <ArrowLeft className="size-4" aria-hidden /> All frameworks
        </Link>
      </PageHead>
      <section className="mx-auto grid max-w-[1240px] gap-4 px-5 pb-20 sm:px-8 lg:grid-cols-2">
        <Reveal>
          <div className="h-full rounded-[26px] bg-surface p-8 ring-1 ring-line sm:p-10">
            <p className="eyebrow-mono text-faint">Who it touches</p>
            <p className="mt-4 text-[20px] leading-snug tracking-[-0.015em]">{f.who}</p>
            {f.note ? <p className="mt-6 border-l-2 border-plasma pl-4 text-[14.5px] leading-relaxed text-muted">{f.note}</p> : null}
          </div>
        </Reveal>
        <Reveal delay={0.08}>
          <div className="h-full rounded-[26px] bg-ink p-8 text-cream sm:p-10">
            <p className="eyebrow-mono text-cream/50">What Soteria checks</p>
            <ul className="mt-5 space-y-3.5">
              {f.checks.map((c) => (
                <li key={c} className="flex items-start gap-3 text-[16px] leading-snug">
                  <Check className="mt-0.5 size-4 shrink-0 text-plasma" aria-hidden /> {c}
                </li>
              ))}
            </ul>
          </div>
        </Reveal>
        <Reveal className="lg:col-span-2">
          <div className="rounded-[26px] p-8 ring-1 ring-line-strong sm:p-10">
            <p className="eyebrow-mono text-faint">Gaps we typically see</p>
            <ul className="mt-5 grid gap-6 md:grid-cols-3">
              {f.gaps.map((g) => (
                <li key={g} className="border-t-2 border-plasma pt-4 text-[15.5px] leading-relaxed text-soft">{g}</li>
              ))}
            </ul>
            <p className="mt-8 text-[13px] text-faint">{SITE.disclaimer}</p>
          </div>
        </Reveal>
      </section>
      <section className="mx-auto max-w-[1240px] px-5 pb-28 sm:px-8">
        <Link href={`/frameworks/${next.slug}`} className="group flex items-center justify-between rounded-[26px] bg-surface p-8 ring-1 ring-line transition-colors hover:bg-raised sm:p-10">
          <span>
            <span className="eyebrow-mono text-faint">Next framework</span>
            <span className="mt-2 block text-[28px] font-semibold tracking-[-0.03em]">{next.name}</span>
          </span>
          <ArrowRight className="size-7 transition-transform group-hover:translate-x-1" aria-hidden />
        </Link>
      </section>
      <RequestSection />
    </>
  )
}

/* ---------------------------------------------------------------- sample */

export function SamplePage() {
  return (
    <>
      <PageHead eyebrow="Sample scorecard" title={<>What <span className="text-plasma">you get</span> back.</>} body={SAMPLE.note} />
      <section className="mx-auto max-w-[1000px] px-5 pb-28 sm:px-8">
        <Reveal>
          <div className="rounded-[30px] bg-raised p-6 shadow-[0_60px_110px_-60px_rgba(5,5,5,0.55)] ring-1 ring-line sm:p-10">
            <div className="flex flex-wrap items-start justify-between gap-6 border-b border-line pb-8">
              <div>
                <p className="eyebrow-mono text-faint">AI regulatory scorecard</p>
                <h2 className="mt-2 text-[34px] font-semibold tracking-[-0.035em]">{SAMPLE.company}</h2>
                <p className="mt-1 text-[14px] text-muted">{SAMPLE.summary}</p>
              </div>
              <div className="text-right">
                <p className="eyebrow-mono text-faint">Overall</p>
                <p className="site-display text-[88px] leading-none">{SAMPLE.grade}</p>
              </div>
            </div>
            <ul className="divide-y divide-line">
              {SAMPLE.rows.map((r) => (
                <li key={r.id} className="grid gap-4 py-8 md:grid-cols-[220px_1fr]">
                  <div>
                    <p className="text-[17px] font-semibold tracking-[-0.02em]">{r.name}</p>
                    <div className="mt-2"><Pill status={r.status} /></div>
                  </div>
                  <div className="space-y-3">
                    {r.quote ? <blockquote className="border-l-2 border-plasma pl-4 font-mono text-[13px] leading-relaxed text-soft">{r.quote}</blockquote> : null}
                    <p className="text-[15.5px] leading-relaxed text-soft">{r.gap}</p>
                    {r.fix ? (
                      <p className="rounded-xl bg-surface px-4 py-3 text-[14.5px] leading-relaxed text-soft ring-1 ring-line">
                        <span className="eyebrow-mono mr-2 text-plasma-text">Fix</span>
                        {r.fix}
                      </p>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
            <p className="border-t border-line pt-6 text-[12.5px] leading-relaxed text-faint">{SITE.disclaimer}</p>
          </div>
        </Reveal>
      </section>
      <RequestSection />
    </>
  )
}

/* ----------------------------------------------------------- about etc. */

export function AboutPage() {
  return (
    <>
      <PageHead
        eyebrow="About"
        title={<>Compliance evidence, <span className="text-plasma">not</span> compliance theatre.</>}
        body="Soteria exists because AI startups lose enterprise deals to paperwork they could have fixed. We find the gap, quote the text and write the fix."
      />
      <section className="mx-auto grid max-w-[1240px] gap-4 px-5 pb-20 sm:px-8 md:grid-cols-3">
        {[
          ['Evidence first', 'If we cannot quote it from your document, we do not report it.'],
          ['People sign off', 'The model drafts. A person verifies every quote and rule date before a client sees it.'],
          ['Honest limits', 'We are a technical risk assessment. We never say violation, and we never give legal advice.'],
        ].map(([t, b], i) => (
          <Reveal key={t} delay={i * 0.07}>
            <div className="h-full rounded-[26px] bg-surface p-8 ring-1 ring-line">
              <h3 className="text-[24px] font-semibold tracking-[-0.03em]">{t}</h3>
              <p className="mt-3 text-[15.5px] leading-relaxed text-muted">{b}</p>
            </div>
          </Reveal>
        ))}
      </section>
      <section className="mx-auto max-w-[1240px] px-5 pb-28 sm:px-8">
        <p className="eyebrow-mono text-faint">Team</p>
        <div className="mt-6 grid gap-4 md:grid-cols-2">
          {TEAM.map((m, i) => (
            <Reveal key={i}>
              <div className="h-full rounded-[26px] p-6 ring-1 ring-line-strong sm:p-8">
                <h3 className="text-[24px] font-semibold tracking-[-0.025em]">{m.name}</h3>
                <p className="font-mono text-[12px] text-faint">{m.role}</p>
                <p className="mt-3 text-[15px] leading-relaxed text-muted">{m.bio}</p>
                {m.linkedin ? (
                  <a href={m.linkedin} target="_blank" rel="noopener noreferrer" className="mt-4 inline-flex items-center gap-1.5 text-[14px] font-medium underline decoration-plasma decoration-2 underline-offset-[6px]">
                    LinkedIn <ArrowUpRight className="size-4" aria-hidden />
                  </a>
                ) : null}
              </div>
            </Reveal>
          ))}
        </div>
      </section>
      <RequestSection />
    </>
  )
}

export function SecurityPage() {
  return (
    <>
      <PageHead eyebrow="Security" title="What we store, and where it goes." body="Plain answers, so your security team can quote them." />
      <section className="mx-auto max-w-[1240px] px-5 pb-28 sm:px-8">
        <div className="grid gap-4 md:grid-cols-2">
          {SECURITY.map((s, i) => (
            <Reveal key={s.title} delay={(i % 2) * 0.06}>
              <div className="h-full rounded-[26px] bg-surface p-8 ring-1 ring-line">
                <h3 className="text-[22px] font-semibold tracking-[-0.025em]">{s.title}</h3>
                <p className="mt-3 text-[15.5px] leading-relaxed text-muted">{s.body}</p>
              </div>
            </Reveal>
          ))}
        </div>
      </section>
      <RequestSection />
    </>
  )
}

/* ------------------------------------------------------------------ blog */

export function BlogIndex() {
  return (
    <>
      <PageHead eyebrow="Notes" title="Notes on AI rules, evidence and buyers." />
      <section className="mx-auto max-w-[1240px] px-5 pb-28 sm:px-8">
        <ul className="divide-y divide-line-strong border-y border-line-strong">
          {POSTS.map((p) => (
            <Reveal as="li" key={p.slug}>
              <Link href={`/blog/${p.slug}`} className="group grid gap-3 py-8 md:grid-cols-[160px_1fr_auto] md:items-center md:gap-8">
                <span className="font-mono text-[12px] text-faint">{p.date} · {p.read}</span>
                <div>
                  <h2 className="text-[26px] font-semibold leading-tight tracking-[-0.03em] group-hover:text-plasma-text">{p.title}</h2>
                  <p className="mt-2 max-w-[640px] text-[15px] text-muted">{p.excerpt}</p>
                </div>
                <ArrowUpRight className="size-5" aria-hidden />
              </Link>
            </Reveal>
          ))}
        </ul>
      </section>
    </>
  )
}

export function BlogPost({ slug }: { slug: string }) {
  const post = POSTS.find((p) => p.slug === slug)
  if (!post) return <NotFoundPage />
  return (
    <>
      <PageHead eyebrow={`${post.date} · ${post.read} read`} title={post.title}>
        <Link href="/blog" className="mt-8 inline-flex items-center gap-2 text-[14px] text-muted hover:text-fg">
          <ArrowLeft className="size-4" aria-hidden /> All notes
        </Link>
      </PageHead>
      <article className="mx-auto max-w-[720px] space-y-6 px-5 pb-20 text-[18px] leading-[1.7] text-soft sm:px-8">
        {post.body.map((para, i) => <p key={i}>{para}</p>)}
        <p className="border-t border-line pt-6 text-[13px] text-faint">{SITE.disclaimer}</p>
      </article>
      <RequestSection />
    </>
  )
}

export function NotFoundPage() {
  return (
    <PageHead eyebrow="404" title="Nothing on record here.">
      <Link href="/" className="mt-8 inline-flex h-12 items-center gap-2 rounded-control bg-ink px-6 text-[15px] font-medium text-cream hover:bg-plasma hover:text-ink">
        Back to the home page
      </Link>
    </PageHead>
  )
}

/* ------------------------------------------------------ policies, contact */

type Section = { h: string; p: string[] }

function Legal({ eyebrow, title, intro, sections }: { eyebrow: string; title: string; intro: string; sections: Section[] }) {
  return (
    <>
      <PageHead eyebrow={eyebrow} title={title} />
      <article className="mx-auto max-w-[720px] space-y-8 px-5 pb-28 text-[16.5px] leading-[1.7] text-soft sm:px-8">
        <p className="font-mono text-[12px] text-faint">Last updated: {CONTACT.updated}</p>
        <p>{intro}</p>
        {sections.map((x) => (
          <section key={x.h}>
            <h2 className="text-[22px] font-semibold tracking-[-0.025em] text-fg">{x.h}</h2>
            {x.p.map((t, i) => (
              <p key={i} className="mt-3">{t}</p>
            ))}
          </section>
        ))}
        <p className="border-t border-line pt-6 text-[13px] text-faint">
          Questions: <a className="underline underline-offset-4" href="/contact">contact us</a>.
        </p>
      </article>
    </>
  )
}

export function RefundPage() {
  return (
    <Legal
      eyebrow="Policy"
      title="Refund and cancellation policy"
      intro="Soteria delivers digital compliance-readiness reports. This policy explains when you can cancel or get a refund."
      sections={[
        { h: 'Delivery', p: ['We deliver your report within 1 to 3 business days after we receive your payment and the website address we need to scan. If we need something from you to start, we will tell you what it is. The clock starts when we have it.'] },
        { h: 'Cancel before work starts', p: ['If you cancel before we begin scanning your pages, you get a full refund.'] },
        { h: 'If we cannot deliver', p: ['If we cannot deliver your report in the agreed time for reasons on our side, you get a full refund.'] },
        { h: 'After delivery', p: [
          'Because the report is a digital product that cannot be returned, we do not offer refunds once it has been delivered, except in the cases below.',
          'If the report contains a material factual error about what your public pages say, we will correct it, or refund you if we cannot.',
          'If the scan could not read your public pages and the report is therefore empty or unusable, we will rescan, or refund you if we still cannot.',
        ] },
        { h: 'How refunds are paid', p: ['Refunds go back to the original payment method. The time to reach your account is usually 5 to 10 business days and depends on your bank or card issuer.'] },
        { h: 'How to ask', p: [`Email ${CONTACT.email} with your report ID or payment reference and a short reason.`] },
      ]}
    />
  )
}

export function TermsPage() {
  return (
    <Legal
      eyebrow="Legal"
      title="Terms of service"
      intro="These terms apply to services provided by Soteria to the person or company that orders a report."
      sections={[
        { h: '1. Who we are', p: [`Soteria (${CONTACT.entity}), ${CONTACT.address}.`] },
        { h: '2. What we provide', p: ['We scan the public pages of a website you name and grade the disclosures we can read against the AI and privacy rules listed in your chosen package. The package you buy (Diagnostic, Remediation or Threat Analysis & Consequences) sets what is included.'] },
        { h: '3. What we do not provide', p: ['Our reports are technical compliance-readiness documentation. They are not legal advice, a legal opinion or a certification that you comply with any law. They score public disclosures only. They do not assess your source code, model behaviour or internal processes, and they are not a penetration test. Get legal advice before relying on a report for a legal decision.'] },
        { h: '4. Limits of the scan', p: ['We grade only the text we can read on your public pages. Policy behind a login, inside a PDF or shown only by client-side scripts may not be read. Laws and court rulings change, so a report reflects the position on the audit date.'] },
        { h: '5. Your responsibilities', p: ['Give us a website you are allowed to have scanned, and answer our questions promptly. You decide what to do with the findings.'] },
        { h: '6. Payment', p: ['Prices are listed in US dollars and are fixed for the package you order. Payments are processed by Razorpay. Bank or card fees on international payments may apply. See our refund and cancellation policy for refunds.'] },
        { h: '7. Confidentiality', p: ['Your report is confidential to you. We will not share it with others without your permission, except where the law requires.'] },
        { h: '8. Intellectual property', p: ['You may use your report internally and share it with your own advisers and customers. We keep our methods and software.'] },
        { h: '9. Liability', p: ['To the extent the law allows, our total liability for any claim about a report is limited to the amount you paid for that report. We are not liable for indirect or consequential losses.'] },
        { h: '10. Changes and governing law', p: ['We may update these terms; the version on this page when you order applies to your order. [GOVERNING LAW AND COURTS]'] },
        { h: '11. Contact', p: [CONTACT.email] },
      ]}
    />
  )
}

export function PrivacyPage() {
  return (
    <Legal
      eyebrow="Legal"
      title="Privacy policy"
      intro="This page explains what personal data Soteria collects through this website and the reports we deliver, why, and who handles it."
      sections={[
        { h: 'What we collect', p: [
          'Request form: your name, work email, company, optional role, what you are interested in, any message you write, and whether you agreed to be contacted.',
          'Report orders: the website address and any documents you send us for grading, and your name and email for the order.',
          'Payments: processed by Razorpay. We receive the payment status, amount and a payment reference; we do not see or store your card number.',
          'Site analytics: if enabled, PostHog records page views and button clicks. Autocapture and session recording are switched off, and nothing is loaded until a project key is configured.',
        ] },
        { h: 'Why we use it', p: ['To reply to your request, produce and deliver your report, take payment, prevent abuse of the form and understand which pages are useful. We do not sell personal data.'] },
        { h: 'Who handles it', p: [
          'Our database host stores form submissions, orders and findings.',
          'Policy text you send leaves our servers only inside the grading call to our model provider (Groq).',
          'Razorpay processes payments. PostHog processes analytics when enabled.',
        ] },
        { h: 'How long we keep it', p: ['[RETENTION PERIOD] unless the law requires longer.'] },
        { h: 'Your choices', p: [`You can ask us to access, correct or delete your personal data by writing to ${CONTACT.email}. We will reply within [RESPONSE TIME].`] },
        { h: 'Grievance contact', p: [`[NAME OF GRIEVANCE CONTACT], ${CONTACT.email}`] },
      ]}
    />
  )
}

export function ContactPage() {
  return (
    <>
      <PageHead eyebrow="Contact" title="Talk to Soteria." body="Questions about a report, a payment or a refund? Write to us and a person will reply." />
      <section className="mx-auto grid max-w-[1000px] gap-4 px-5 pb-20 sm:px-8 md:grid-cols-2">
        {[
          ['Business', CONTACT.entity],
          ['Email', CONTACT.email],
          ['Phone', CONTACT.phone],
          ['Address', CONTACT.address],
        ].map(([k, v]) => (
          <div key={k} className="rounded-[26px] bg-surface p-8 ring-1 ring-line">
            <p className="eyebrow-mono text-faint">{k}</p>
            <p className="mt-3 text-[18px] text-fg">{v}</p>
          </div>
        ))}
      </section>
      <RequestSection />
    </>
  )
}
