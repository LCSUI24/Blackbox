import "server-only";

import type { Result } from "@/lib/types";

export type DashboardMode = "public-demo" | "private";

export type ServerEnv = {
  mode: DashboardMode;
  apiUrl: string;
  readKey: string;
  demoUrl: string;
  demoRateLimitPerHour: number;
  trustProxy: boolean;
};

function misconfigured(message: string): Result<never> {
  return {
    ok: false,
    status: 503,
    error: { code: "dashboard_misconfigured", message, details: [] },
  };
}

function httpUrl(raw: string | undefined): string | null {
  if (!raw) return null;
  try {
    const u = new URL(raw);
    return u.protocol === "http:" || u.protocol === "https:"
      ? raw.replace(/\/+$/, "")
      : null;
  } catch {
    return null;
  }
}

/** Reads and validates DASHBOARD_* at call time only (Req 9.1, 9.10, 9.11). */
export function serverEnv(): Result<ServerEnv> {
  const e = process.env;
  const mode = e.DASHBOARD_MODE || "public-demo";
  if (mode !== "public-demo" && mode !== "private") {
    return misconfigured(
      "dashboard misconfigured: DASHBOARD_MODE must be 'public-demo' or 'private'",
    );
  }
  const readKey = e.DASHBOARD_API_READ_KEY ?? "";
  if (!readKey.startsWith("bbr_")) {
    return misconfigured(
      "dashboard misconfigured: DASHBOARD_API_READ_KEY must start with 'bbr_'",
    );
  }
  const apiUrl = httpUrl(e.DASHBOARD_API_URL);
  if (apiUrl === null) {
    return misconfigured(
      "dashboard misconfigured: DASHBOARD_API_URL must be an http(s) URL",
    );
  }
  const demoUrl = httpUrl(e.DASHBOARD_DEMO_URL);
  if (demoUrl === null) {
    return misconfigured(
      "dashboard misconfigured: DASHBOARD_DEMO_URL must be an http(s) URL",
    );
  }
  const rawLimit = e.DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR || "20";
  const demoRateLimitPerHour = Number(rawLimit);
  if (!/^\d+$/.test(rawLimit) || demoRateLimitPerHour < 1) {
    return misconfigured(
      "dashboard misconfigured: DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR must be a positive integer",
    );
  }
  return {
    ok: true,
    data: {
      mode,
      apiUrl,
      readKey,
      demoUrl,
      demoRateLimitPerHour,
      trustProxy: e.DASHBOARD_TRUST_PROXY === "true",
    },
  };
}
