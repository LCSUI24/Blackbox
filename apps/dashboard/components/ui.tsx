import type { ComponentPropsWithoutRef, ReactNode } from "react";
/** Shared focus outline; the a11y e2e checks `outline`, so no `ring` (design.md, Focus). */
export const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";
// Color/border 150 ms, press transform 200 ms (both zeroed under reduced motion).
const BASE = `inline-flex min-h-11 select-none items-center justify-center gap-2 rounded-md px-3 py-1.5 text-sm transition-[color,background-color,border-color,transform] duration-150 active:translate-y-px disabled:cursor-not-allowed disabled:opacity-60 disabled:active:translate-y-0 md:min-h-8 ${FOCUS}`;
/** Secondary button or button-styled link. */
export const BUTTON = `${BASE} border border-control bg-raised text-fg shadow-card hover:border-fg-subtle hover:bg-overlay active:bg-surface`;
/** Primary action: the single brand-filled button on a view. */
export const BUTTON_PRIMARY = `${BASE} border border-brand bg-brand font-medium text-canvas shadow-card hover:border-brand-hover hover:bg-brand-hover active:border-brand-press active:bg-brand-press`;
/** Card surface: one surface step up, strong outline, soft top sheen. */
export const CARD = "rounded-lg border border-line-strong bg-surface bg-sheen shadow-card";
/** Card region; `label` (accessible name) defaults to `title`. */
export function Panel({
  label,
  title,
  actions,
  children,
  ...rest
}: {
  label?: string;
  title: string;
  actions?: ReactNode;
  children: ReactNode;
} & Pick<ComponentPropsWithoutRef<"section">, "role" | "onKeyDown">) {
  return (
    <section {...rest} aria-label={label ?? title} className={`flex min-w-0 flex-col ${CARD}`}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="font-mono text-sm font-semibold tracking-tight">{title}</h2>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
      <div className="flex flex-col gap-3 p-4">{children}</div>
    </section>
  );
}
/** Page section heading with optional right-aligned actions. */
export function SectionHeader({ title, actions }: { title: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="font-mono text-base font-semibold">{title}</h2>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}
/** Page title block: mono brand eyebrow, the page's single `h1`, right-aligned actions. */
export function PageHeader({
  eyebrow,
  title,
  actions,
}: {
  eyebrow?: ReactNode;
  title: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3 border-b border-line pb-5">
      <div className="flex min-w-0 flex-col gap-1.5">
        {eyebrow ? (
          <p className="flex flex-wrap items-center gap-2 font-mono text-xs font-medium uppercase tracking-[0.14em] text-brand">
            <span aria-hidden="true" className="h-px w-4 bg-brand" />
            {eyebrow}
          </p>
        ) : null}
        <h1 className="break-words text-xl font-semibold tracking-tight text-fg md:text-2xl">{title}</h1>
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}
