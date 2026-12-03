"use client";
import { FlaskConical, LayoutDashboard, Siren } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useId } from "react";
import { FOCUS } from "@/components/ui";
const SECTIONS = [
  {
    label: "Monitor",
    items: [
      { href: "/", label: "Overview", Icon: LayoutDashboard },
      { href: "/incidents", label: "Incidents", Icon: Siren },
    ],
  },
  { label: "Try", items: [{ href: "/demo", label: "Playground", Icon: FlaskConical }] },
];
// Indicator offset per active href. Section labels are h-9, items h-11 (lg:h-9), with no gaps,
// so Overview = 1 label, Incidents = 1 label + 1 item, Playground = 2 labels + 2 items.
const INDICATOR: Record<string, string> = {
  "/": "translate-y-9",
  "/incidents": "translate-y-20 lg:translate-y-18",
  "/demo": "translate-y-40 lg:translate-y-36",
};
/** `/` matches exactly; other items match their path and any sub-path. */
export function isActive(href: string, path: string): boolean {
  return href === "/" ? path === "/" : path === href || path.startsWith(`${href}/`);
}
/** Sectioned main navigation; `onNavigate` lets the mobile drawer close on any link click. */
export function NavLinks({ onNavigate }: { onNavigate?: () => void }) {
  const path = usePathname();
  const uid = useId(); // sidebar and drawer may both be in the DOM
  const active = SECTIONS.flatMap((s) => s.items).find((i) => isActive(i.href, path))?.href;
  return (
    <nav aria-label="Main" className="relative px-3">
      {/* One brand bar that slides to the active item (transform only, zeroed by reduced motion). */}
      <span
        aria-hidden="true"
        className={`pointer-events-none absolute left-3 top-0 flex h-11 w-0.5 items-center transition-[transform,opacity] duration-200 ease-out lg:h-9 ${
          active ? `opacity-100 ${INDICATOR[active]}` : "opacity-0"
        }`}
      >
        <span className="h-5 w-full rounded-full bg-brand" />
      </span>
      {SECTIONS.map((section) => (
        <div key={section.label}>
          <p
            id={`${uid}-${section.label}`}
            className="flex h-9 items-end px-3 pb-1.5 font-mono text-[11px] font-medium uppercase tracking-[0.14em] text-fg-muted"
          >
            {section.label}
          </p>
          <ul aria-labelledby={`${uid}-${section.label}`}>
            {section.items.map(({ href, label, Icon }) => {
              const current = href === active;
              return (
                <li key={href}>
                  <Link
                    href={href}
                    onClick={onNavigate}
                    aria-current={current ? "page" : undefined}
                    className={`group flex h-11 items-center gap-2.5 rounded-md px-3 transition-colors duration-150 active:bg-sunken lg:h-9 ${
                      current ? "bg-raised font-medium text-fg" : "text-fg-muted hover:bg-raised/60 hover:text-fg"
                    } ${FOCUS}`}
                  >
                    <Icon
                      aria-hidden="true"
                      className={`size-4 shrink-0 transition-colors duration-150 ${
                        current ? "text-brand" : "text-fg-muted group-hover:text-fg"
                      }`}
                    />
                    {label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}
