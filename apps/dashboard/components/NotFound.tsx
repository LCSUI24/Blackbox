import Link from "next/link";
import { SearchX } from "lucide-react";

export function NotFound({ what = "page" }: { what?: string }) {
  return (
    <section className="flex flex-col items-start gap-3 rounded-md border border-line bg-surface p-6">
      <h1 className="flex items-center gap-2 font-mono text-xl font-semibold">
        <SearchX aria-hidden="true" className="size-5 text-fg-muted" />
        Not found
      </h1>
      <p className="text-fg-muted">This {what} does not exist or is not part of this project.</p>
      <Link
        href="/"
        className="rounded-md border border-control px-3 py-1.5 transition-colors duration-150 hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
      >
        Back to overview
      </Link>
    </section>
  );
}
