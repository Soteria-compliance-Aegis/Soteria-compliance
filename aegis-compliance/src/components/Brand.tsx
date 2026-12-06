import { cx } from '../lib/cx'

/**
 * Soteria mark: a cream S built from two arcs on an ink tile, with an orchid
 * dot at the center.
 */
export function SoteriaMark({ className, tone = 'ink' }: { className?: string; tone?: 'ink' | 'cream' }) {
  const tile = tone === 'ink' ? '#050505' : '#ece6dc'
  const arcs = tone === 'ink' ? '#ece6dc' : '#050505'
  return (
    <svg viewBox="0 0 512 512" className={cx('size-7', className)} aria-hidden>
      <rect width="512" height="512" rx="116" fill={tile} />
      <g fill="none" stroke={arcs} strokeWidth="38" strokeLinecap="round">
        <path d="M330 182A74 74 0 1 0 210.44 240.31" />
        <path d="M301.56 271.69A74 74 0 1 1 182 330" />
      </g>
      <circle cx="256" cy="256" r="16" fill="#e65bc4" />
    </svg>
  )
}

export function SoteriaLogo({ className, tone = 'ink' }: { className?: string; tone?: 'ink' | 'cream' }) {
  return (
    <span className={cx('inline-flex items-center gap-2.5', className)}>
      <SoteriaMark tone={tone} />
      <span className={cx('text-[19px] font-semibold leading-none tracking-[-0.03em]', tone === 'ink' ? 'text-fg' : 'text-cream')}>
        Soteria
      </span>
    </span>
  )
}
