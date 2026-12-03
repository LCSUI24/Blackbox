import "server-only";

import { api, upstreamUnauthorizedCount } from "@/lib/api";
import { serverEnv } from "@/lib/env";
import type { Result } from "@/lib/types";

// 401 count at the time of the last positive check; null = not verified.
let verifiedAt: number | null = null;

/** Mode and demo-project check; call first in every page and BFF route (Req 9.7-9.10). */
export async function guard(): Promise<Result<void>> {
  const env = serverEnv();
  if (!env.ok) return env;
  if (env.data.mode === "private") return { ok: true, data: undefined };

  const seen = upstreamUnauthorizedCount();
  if (verifiedAt === seen) return { ok: true, data: undefined };
  verifiedAt = null;

  const overview = await api.overview();
  if (!overview.ok) return overview;
  if (overview.data.project.is_demo !== true) {
    return {
      ok: false,
      status: 503,
      error: {
        code: "dashboard_misconfigured",
        message: "dashboard misconfigured: public mode requires a demo project",
        details: [],
      },
    };
  }
  verifiedAt = seen;
  return { ok: true, data: undefined };
}
