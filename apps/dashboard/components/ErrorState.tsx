"use client";

import { useRouter } from "next/navigation";
import { RotateCw, ServerCrash, TriangleAlert } from "lucide-react";

/**
 * Error state for pages (Req 14.2, 14.4, 9.8). `message` must be the fixed
 * Error_Body message, never upstream input. Misconfiguration shows no retry and
 * no telemetry.
 */
export function ErrorState({
  code,
  message,
  retry,
}: {
  code: string;
  message?: string;
  retry?: () => void;
}) {
  const router = useRouter();
  const misconfigured = code === "dashboard_misconfigured";
  const unreachable = code === "upstream_unavailable";
  const title = misconfigured
    ? "Dashboard misconfigured"
    : unreachable
      ? "API unreachable"
      : "Something went wrong";
  const Icon = unreachable ? ServerCrash : TriangleAlert;

  return (
    <section
      role="alert"
      className="flex flex-col items-start gap-3 rounded-md border border-incident bg-incident-tint p-6"
    >
      <h2 className="flex items-center gap-2 font-mono text-base font-semibold text-incident">
        <Icon aria-hidden="true" className="size-4" />
        {title}
      </h2>
      {message ? <p className="text-fg">{message}</p> : null}
      <p className="text-fg-muted">
        Error code: <code className="font-mono text-fg">{code}</code>
      </p>
      {misconfigured ? null : (
        <button
          type="button"
          onClick={retry ?? (() => router.refresh())}
          className="inline-flex items-center gap-2 rounded-md border border-control bg-raised px-3 py-1.5 transition-colors duration-150 hover:bg-surface focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
        >
          <RotateCw aria-hidden="true" className="size-4" />
          Retry
        </button>
      )}
    </section>
  );
}
