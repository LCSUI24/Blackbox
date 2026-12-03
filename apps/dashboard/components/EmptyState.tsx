import Link from "next/link";
import { Inbox } from "lucide-react";
import type { ReactNode } from "react";

export function EmptyState({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: { href: string; label: string };
}) {
  return (
    <section className="flex flex-col items-start gap-3 rounded-md border border-line bg-surface p-6">
      <h2 className="flex items-center gap-2 font-mono text-base font-semibold">
        <Inbox aria-hidden="true" className="size-4 text-fg-muted" />
        {title}
      </h2>
      {children ? <div className="text-fg-muted">{children}</div> : null}
      {action ? (
        <Link
          href={action.href}
          className="rounded-md border border-control px-3 py-1.5 transition-colors duration-150 hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
        >
          {action.label}
        </Link>
      ) : null}
    </section>
  );
}
