import "server-only";

import { serverEnv } from "@/lib/env";
import type {
  Activity,
  Analysis,
  DemoReset,
  DemoTrigger,
  ErrorBody,
  ErrorDetail,
  EventsResponse,
  GenerateTest,
  IncidentDetail,
  IncidentItem,
  Investigation,
  Overview,
  Page,
  Range,
  Result,
  StateResponse,
  TestArtifact,
  TraceSummary,
  TriggerResult,
  Verification,
} from "@/lib/types";

const TIMEOUT_MS = 5000;

const UPSTREAM_UNAVAILABLE: ErrorBody["error"] = {
  code: "upstream_unavailable",
  message: "Upstream service unavailable",
  details: [],
};

const UPSTREAM_ERROR: ErrorBody["error"] = {
  code: "upstream_error",
  message: "Upstream returned an unexpected error",
  details: [],
};

// Bumped on every upstream 401 so guard() can drop a cached demo check (Req 9.7).
let unauthorizedCount = 0;
export function upstreamUnauthorizedCount(): number {
  return unauthorizedCount;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function pickDetail(d: unknown): ErrorDetail[] {
  if (!isRecord(d) || typeof d.reason !== "string") return [];
  return [
    {
      event_index: typeof d.event_index === "number" ? d.event_index : null,
      field: typeof d.field === "string" ? d.field : null,
      reason: d.reason,
    },
  ];
}

/** Keeps only code/message/details from an upstream Error_Body (Req 9.4). */
export function pickError(body: unknown): ErrorBody["error"] {
  const e = isRecord(body) ? body.error : undefined;
  if (!isRecord(e) || typeof e.code !== "string" || typeof e.message !== "string") {
    return UPSTREAM_ERROR;
  }
  const details = Array.isArray(e.details) ? e.details.flatMap(pickDetail) : [];
  return { code: e.code, message: e.message, details };
}

async function call<T>(
  target: "api" | "demo",
  path: string,
  body?: unknown,
  timeoutMs = TIMEOUT_MS,
): Promise<Result<T>> {
  const env = serverEnv();
  if (!env.ok) return env;
  const { apiUrl, demoUrl, readKey } = env.data;
  const url = target === "api" ? `${apiUrl}/api/v1${path}` : `${demoUrl}${path}`;
  const headers: Record<string, string> = {};
  if (target === "api") headers.authorization = `Bearer ${readKey}`;
  if (body !== undefined) headers["content-type"] = "application/json";
  try {
    const res = await fetch(url, {
      method: body === undefined ? "GET" : "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (res.status === 401 && target === "api") unauthorizedCount += 1;
    if (res.status === 204) return { ok: true, data: undefined as T }; // Req 9.12
    const parsed: unknown = await res.json();
    if (res.ok) return { ok: true, data: parsed as T };
    return { ok: false, status: res.status, error: pickError(parsed) };
  } catch {
    // Network error, timeout or a non-JSON body (Req 9.5).
    return { ok: false, status: 502, error: UPSTREAM_UNAVAILABLE };
  }
}

const qs = (params?: URLSearchParams): string => {
  const s = params?.toString();
  return s ? `?${s}` : "";
};
const id = (v: string): string => encodeURIComponent(v);

export const api = {
  overview: () => call<Overview>("api", "/overview"),
  activity: (range: Range) =>
    call<Activity>("api", `/overview/activity?range=${range}`),
  incidents: (params?: URLSearchParams) =>
    call<Page<IncidentItem>>("api", `/incidents${qs(params)}`),
  incident: (incidentId: string) =>
    call<IncidentDetail>("api", `/incidents/${id(incidentId)}`),
  traces: (params?: URLSearchParams) =>
    call<Page<TraceSummary>>("api", `/traces${qs(params)}`),
  trace: (traceId: string) => call<TraceSummary>("api", `/traces/${id(traceId)}`),
  events: (traceId: string) =>
    call<EventsResponse>("api", `/traces/${id(traceId)}/events`),
  state: (traceId: string) =>
    call<StateResponse>("api", `/traces/${id(traceId)}/state`),
  investigation: (incidentId: string) =>
    call<Investigation>("api", `/incidents/${id(incidentId)}/investigation`),
  // Upstream timeouts per Req 5.6: the model call is capped at 20 s, verify at 90 s.
  analyze: (incidentId: string) =>
    call<Analysis>("api", `/incidents/${id(incidentId)}/analysis`, {}, 25_000),
  generateTest: (incidentId: string, body: GenerateTest) =>
    call<TestArtifact>("api", `/incidents/${id(incidentId)}/tests`, body),
  verify: (testId: string) =>
    call<Verification>("api", `/tests/${id(testId)}/verify`, {}, 95_000),
};

export const demo = {
  trigger: (body: DemoTrigger) => call<TriggerResult>("demo", "/demo/trigger", body),
  reset: (body: DemoReset) => call<void>("demo", "/demo/reset", body),
};
