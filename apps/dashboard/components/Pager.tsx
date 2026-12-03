import Link from "next/link";
import { ChevronRight, ChevronsLeft } from "lucide-react";

const LINK =
  "inline-flex items-center gap-1.5 rounded-md border border-control px-3 py-1.5 transition-colors duration-150 hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand";

/** Keyset pager: hrefs carry the cursor in the URL (Req 11.4); null hides a link. */
export function Pager({ firstHref, nextHref }: { firstHref: string | null; nextHref: string | null }) {
  if (firstHref === null && nextHref === null) return null;
  return (
    <nav aria-label="Pagination" className="flex items-center justify-between gap-2">
      {firstHref !== null ? (
        <Link href={firstHref} className={LINK}>
          <ChevronsLeft aria-hidden="true" className="size-4" />
          First page
        </Link>
      ) : (
        <span />
      )}
      {nextHref !== null ? (
        <Link href={nextHref} className={LINK}>
          Next page
          <ChevronRight aria-hidden="true" className="size-4" />
        </Link>
      ) : null}
    </nav>
  );
}
