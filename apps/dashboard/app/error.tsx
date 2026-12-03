"use client";

import { ErrorState } from "@/components/ErrorState";

// Production hides thrown messages, so only a fixed code is shown (Req 14.4).
export default function Error({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <ErrorState code="unexpected_error" retry={reset} />;
}
