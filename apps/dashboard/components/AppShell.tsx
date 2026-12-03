import Link from "next/link";
import type { ReactNode } from "react";

const NAV = [
  { href: "/", label: "Overview" },
  { href: "/incidents", label: "Incidents" },
  // /traces list page arrives with task 13.8
  { href: "/demo", label: "Demo" },
];

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <a
        href="#main"
        className={`sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-10 focus:rounded-md focus:bg-raised focus:px-3 focus:py-2 ${FOCUS}`}
      >
        Skip to main content
      </a>
      <header className="border-b border-line bg-surface md:w-48 md:shrink-0 md:border-b-0 md:border-r">
        <Link
          href="/"
          className={`flex items-center gap-2 px-4 py-3 font-mono text-base font-semibold ${FOCUS}`}
        >
          {/* Brand mark: small recorder-orange dot. */}
          <svg aria-hidden="true" viewBox="0 0 10 10" className="size-2.5 fill-brand">
            <circle cx="5" cy="5" r="5" />
          </svg>
          BlackBox
        </Link>
        <nav aria-label="Main">
          <ul className="flex flex-wrap gap-1 px-2 pb-2 md:flex-col">
            {NAV.map((item) => (
              <li key={item.href}>
                <Link
                  href={item.href}
                  className={`block rounded-md px-2 py-1.5 text-fg-muted transition-colors duration-150 hover:bg-raised hover:text-fg ${FOCUS}`}
                >
                  {item.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main id="main" tabIndex={-1} className="min-w-0 flex-1 p-4 md:p-6">
        {children}
      </main>
    </div>
  );
}
