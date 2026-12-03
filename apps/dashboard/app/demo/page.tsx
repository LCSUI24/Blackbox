import { DemoPanel } from "@/components/DemoPanel";
import { ErrorState } from "@/components/ErrorState";
import { PageHeader } from "@/components/ui";
import { guard } from "@/lib/guard";

export const dynamic = "force-dynamic";

export default async function DemoPage() {
  const g = await guard();
  if (!g.ok) return <ErrorState code={g.error.code} message={g.error.message} />;
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3">
        <PageHeader eyebrow="Interactive playground" title="Checkout demo" />
        <p className="max-w-prose text-fg-muted">
          A new synthetic user buys one item. Pick a scenario and code variant, run the checkout,
          and BlackBox records the request through the real SDK and collector. This page then
          opens the recorded evidence.
        </p>
      </div>
      <DemoPanel />
    </div>
  );
}
