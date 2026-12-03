/**
 * Flight-recorder mark (recorder case with a captured trace that ends in a record dot), the mono
 * wordmark and the tagline. The mark is decorative; the wordmark names the link.
 */
export function Logo() {
  return (
    <span className="flex items-center gap-2.5">
      <span
        aria-hidden="true"
        className="relative grid size-8 shrink-0 place-items-center rounded-lg border border-line-strong bg-linear-to-b from-overlay to-sunken shadow-card"
      >
        <svg viewBox="0 0 24 24" fill="none" strokeLinecap="round" strokeLinejoin="round" className="size-5">
          {/* Rewind tick marks: the recorded tape behind the trace. */}
          <path d="M4 7.5h16M4 16.5h16" className="stroke-line-strong" strokeWidth="1.25" strokeDasharray="1 2.5" />
          <path
            d="M3 12h4.5l1.75-4 3 8.5 2.25-6 1.25 1.5H17"
            pathLength={1}
            className="stroke-brand motion-safe:animate-draw"
            strokeWidth="1.9"
          />
          <circle cx="19.5" cy="12" r="2" className="fill-brand" />
        </svg>
      </span>
      <span className="flex min-w-0 flex-col leading-tight">
        <span className="font-mono text-[15px] font-semibold tracking-tight text-fg">
          Black<span className="text-brand">Box</span>
        </span>
        <span className="font-mono text-[11px] tracking-wide text-fg-muted">Rewind. Reproduce. Repair.</span>
      </span>
    </span>
  );
}
