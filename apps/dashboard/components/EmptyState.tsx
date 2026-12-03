import Link from "next/link";
import { Inbox } from "lucide-react";
import type { ReactNode } from "react";
import { BUTTON } from "@/components/ui";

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
    <section className="flex flex-col items-start gap-3 rounded-md border border-dashed border-control bg-surface p-6">
      <h2 className="flex items-center gap-2 font-mono text-base font-semibold">
        <span aria-hidden="true" className="flex size-8 items-center justify-center rounded-md bg-raised">
          <Inbox className="size-4 text-fg-muted" />
        </span>
        {title}
      </h2>
      {children ? <div className="max-w-prose text-sm text-fg-muted">{children}</div> : null}
      {action ? (
        <Link href={action.href} className={BUTTON}>
          {action.label}
        </Link>
      ) : null}
    </section>
  );
}
