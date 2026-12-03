import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { IncidentTable } from "@/components/IncidentTable";
import { Pager } from "@/components/Pager";
import { PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import { guard } from "@/lib/guard";

export const dynamic = "force-dynamic";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function IncidentsPage({ searchParams }: { searchParams: SearchParams }) {
  const g = await guard();
  if (!g.ok) return <ErrorState code={g.error.code} message={g.error.message} />;

  // Only a single string is forwarded; the API validates it (bad cursor â†’ 422 â†’ ErrorState).
  const raw = (await searchParams).cursor;
  const cursor = typeof raw === "string" ? raw : undefined;
  const params = new URLSearchParams();
  if (cursor !== undefined) params.set("cursor", cursor);

  const page = await api.incidents(params);
  const now = new Date(); // one anchor for every relative time on this render
  let body;
  if (!page.ok) {
    body = <ErrorState code={page.error.code} message={page.error.message} />;
  } else if (page.data.items.length === 0) {
    body = (
      <EmptyState
        title="No incidents"
        action={cursor !== undefined ? { href: "/incidents", label: "First page" } : { href: "/demo", label: "Run the demo" }}
      >
        {cursor !== undefined
          ? "There are no more incidents after this page."
          : "BlackBox has not recorded any incidents yet."}
      </EmptyState>
    );
  } else {
    const next = page.data.next_cursor;
    body = (
      <>
        <IncidentTable items={page.data.items} now={now} />
        <Pager
          firstHref={cursor !== undefined ? "/incidents" : null}
          nextHref={next !== null ? `/incidents?${new URLSearchParams({ cursor: next })}` : null}
        />
      </>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow={
          page.ok ? (
            <>
              Incidents
              <span className="tabular-nums text-fg-muted">· {page.data.items.length} on this page</span>
            </>
          ) : (
            "Incidents"
          )
        }
        title="Incidents"
      />
      {body}
    </div>
  );
}
