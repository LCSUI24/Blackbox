"use client";

import { useRouter } from "next/navigation";
import { RotateCw, ServerCrash, TriangleAlert } from "lucide-react";
import { BUTTON } from "@/components/ui";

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
      className="flex flex-col items-start gap-3 rounded-md border border-incident border-l-4 bg-incident-tint p-6"
    >
      <h2 className="flex items-center gap-2 font-mono text-base font-semibold text-incident">
        <Icon aria-hidden="true" className="size-5" />
        {title}
      </h2>
      {message ? <p className="max-w-prose text-sm text-fg">{message}</p> : null}
      <p className="text-sm text-fg">
        Error code: <code className="font-mono text-fg">{code}</code>
      </p>
      {misconfigured ? null : (
        <button
          type="button"
          onClick={retry ?? (() => router.refresh())}
          className={BUTTON}
        >
          <RotateCw aria-hidden="true" className="size-4" />
          Retry
        </button>
      )}
    </section>
  );
}
