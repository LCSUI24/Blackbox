import { DemoPanel } from "@/components/DemoPanel";
import { ErrorState } from "@/components/ErrorState";
import { guard } from "@/lib/guard";

export const dynamic = "force-dynamic";

export default async function DemoPage() {
  const g = await guard();
  if (!g.ok) return <ErrorState code={g.error.code} message={g.error.message} />;

  return (
    <div className="flex flex-col gap-4">
      <header className="flex flex-col gap-1">
        <h1 className="font-mono text-xl font-semibold">Checkout demo</h1>
        <p className="text-fg-muted">
          A new synthetic user with Rp 500,000 buys for Rp 150,000. BlackBox records the request
          through the real SDK and collector, then this page opens the recorded evidence.
        </p>
      </header>
      <DemoPanel />
    </div>
  );
}
