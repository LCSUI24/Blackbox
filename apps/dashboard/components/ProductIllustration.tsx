/** Original, locally bundled product art: flight-recorder-styled wireless headphones on a lit stage. */
export function ProductIllustration() {
  return (
    <div
      aria-hidden="true"
      className="relative flex items-center overflow-hidden rounded-lg border border-line bg-sunken shadow-[inset_0_1px_0_rgb(255_255_255/0.03)]"
    >
      <svg viewBox="0 0 400 300" className="block h-auto w-full" focusable="false">
        <defs>
          <radialGradient id="pi-light" cx="50%" cy="38%" r="60%">
            <stop offset="0" stopColor="var(--color-brand)" stopOpacity="0.16" />
            <stop offset="0.45" stopColor="var(--color-fg)" stopOpacity="0.04" />
            <stop offset="1" stopColor="var(--color-sunken)" stopOpacity="0" />
          </radialGradient>
          <radialGradient id="pi-floor" cx="50%" cy="50%" r="50%">
            <stop offset="0" stopColor="#000" stopOpacity="0.7" />
            <stop offset="1" stopColor="#000" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="pi-band" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="var(--color-control)" />
            <stop offset="1" stopColor="var(--color-raised)" />
          </linearGradient>
          <linearGradient id="pi-shell" x1="0" y1="0" x2="0.4" y2="1">
            <stop offset="0" stopColor="var(--color-overlay)" />
            <stop offset="0.55" stopColor="var(--color-raised)" />
            <stop offset="1" stopColor="var(--color-sunken)" />
          </linearGradient>
          <linearGradient id="pi-plate" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="var(--color-surface)" />
            <stop offset="1" stopColor="var(--color-sunken)" />
          </linearGradient>
          <linearGradient id="pi-accent" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="var(--color-brand-hover)" />
            <stop offset="1" stopColor="var(--color-brand-press)" />
          </linearGradient>
          <linearGradient id="pi-spec" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="var(--color-fg)" stopOpacity="0.32" />
            <stop offset="1" stopColor="var(--color-fg)" stopOpacity="0" />
          </linearGradient>
          {/* One ear cup, drawn for the left side and mirrored for the right. */}
          <g id="pi-cup">
            <rect x="104" y="146" width="40" height="112" rx="18" fill="var(--color-sunken)" />
            <rect x="110" y="152" width="30" height="100" rx="14" fill="var(--color-surface)" />
            <rect x="64" y="138" width="82" height="128" rx="36" fill="url(#pi-shell)" />
            <rect x="64.5" y="138.5" width="81" height="127" rx="35.5" fill="none" stroke="var(--color-line-strong)" />
            <rect x="76" y="154" width="58" height="96" rx="26" fill="url(#pi-plate)" />
            <circle cx="105" cy="202" r="22" fill="none" stroke="url(#pi-accent)" strokeWidth="3" />
            <circle cx="105" cy="202" r="15" fill="var(--color-sunken)" />
            <circle cx="105" cy="202" r="11" fill="none" stroke="var(--color-line)" />
            <circle cx="105" cy="202" r="6" fill="none" stroke="var(--color-line)" />
            <circle cx="105" cy="202" r="2" fill="var(--color-control)" />
            <circle cx="105" cy="168" r="3" fill="var(--color-brand)" />
            <circle cx="105" cy="168" r="6" fill="var(--color-brand)" opacity="0.18" />
            {[
              [86, 166],
              [124, 166],
              [86, 238],
              [124, 238],
            ].map(([x, y]) => (
              <circle key={`${x}-${y}`} cx={x} cy={y} r="2" fill="var(--color-line-strong)" />
            ))}
            <path d="M88 236h34" stroke="var(--color-brand)" strokeWidth="2" strokeLinecap="round" strokeDasharray="5 4" />
            <path d="M76 176c2-18 12-30 28-34" fill="none" stroke="url(#pi-spec)" strokeWidth="5" strokeLinecap="round" />
            <rect x="92" y="114" width="16" height="30" rx="5" fill="url(#pi-band)" stroke="var(--color-line-strong)" />
            <path d="M96 122h8M96 128h8M96 134h8" stroke="var(--color-brand)" strokeWidth="1.5" strokeLinecap="round" />
          </g>
        </defs>

        <rect width="400" height="300" fill="url(#pi-light)" />
        <path d="M24 262h352" stroke="var(--color-line)" strokeOpacity="0.6" />
        <ellipse cx="200" cy="272" rx="150" ry="12" fill="url(#pi-floor)" />

        <path d="M100 124C96 38 304 38 300 124" fill="none" stroke="var(--color-sunken)" strokeWidth="24" strokeLinecap="round" />
        <path d="M100 124C96 38 304 38 300 124" fill="none" stroke="url(#pi-band)" strokeWidth="18" strokeLinecap="round" />
        <path d="M112 116C112 60 288 60 288 116" fill="none" stroke="var(--color-surface)" strokeWidth="6" strokeLinecap="round" />
        <path d="M126 70C160 46 240 46 274 70" fill="none" stroke="url(#pi-spec)" strokeWidth="3" strokeLinecap="round" />
        <rect x="180" y="47" width="40" height="12" rx="3" fill="url(#pi-accent)" />
        <path d="M188 53h24" stroke="var(--color-canvas)" strokeWidth="2" strokeLinecap="round" />

        <use href="#pi-cup" />
        <use href="#pi-cup" transform="translate(400 0) scale(-1 1)" />
      </svg>
    </div>
  );
}
