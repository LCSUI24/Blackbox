import "server-only";

// Shared steps for the BFF route handlers (Req 9.4, 19.2-19.4, 19.9, 23).
// Every error body uses one fixed message per code and never echoes request values.

import { readCappedJson } from "@/lib/body";
import { serverEnv } from "@/lib/env";
import { guard } from "@/lib/guard";
import { clientKey, type Limiter } from "@/lib/ratelimit";
import type { ErrorDetail, Result } from "@/lib/types";

const MESSAGES: Record<string, string> = {
  unsupported_media_type: "Content-Type must be application/json",
  validation_error: "Request validation failed",
  rate_limited: "Too many requests",
};

export function errorResponse(
  status: number,
  error: { code: string; message: string; details: ErrorDetail[] },
  headers?: HeadersInit,
): Response {
  // Only code/message/details: upstream headers are never forwarded (Req 9.4).
  return Response.json(
    { error: { code: error.code, message: error.message, details: error.details } },
    { status, headers },
  );
}

function fixed(status: number, code: string, details: ErrorDetail[] = [], headers?: HeadersInit) {
  return errorResponse(status, { code, message: MESSAGES[code] ?? code, details }, headers);
}

// A forwarded upstream 429 (demo_busy) gets a Retry-After too.
export const resultError = (r: Extract<Result<unknown>, { ok: false }>): Response =>
  errorResponse(r.status, r.error, r.status === 429 ? { "retry-after": "1" } : undefined);

// Mirrors blackbox.redaction.is_forbidden (packages/blackbox-sdk/blackbox/redaction.py).
const FORBIDDEN = [
  "password", "passwd", "secret", "token", "key", "authorization", "auth", "cookie",
  "session", "credential", "credentials", "credit_card", "card_number", "cvv", "ssn", "pin",
];
export function isForbidden(key: string): boolean {
  const norm = key.toLowerCase().replace(/[-. ]/g, "_");
  return FORBIDDEN.some((w) => norm === w || norm.endsWith(`_${w}`));
}

const detail = (field: string | null, reason: string): ErrorDetail => ({
  event_index: null,
  field: field !== null && isForbidden(field) ? "<redacted>" : field,
  reason,
});

export const validationError = (details: ErrorDetail[]): Response =>
  fixed(422, "validation_error", details);

/**
 * Validate an exact allowlist of string fields. Each checker returns true if the value
 * is acceptable. Returns the error details (empty when valid), never the values.
 */
export function allowlist(
  body: unknown,
  fields: Record<string, (v: unknown) => boolean>,
): ErrorDetail[] {
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return [detail(null, "invalid_type")];
  }
  const obj = body as Record<string, unknown>;
  const out: ErrorDetail[] = [];
  for (const k of Object.keys(obj)) {
    if (!(k in fields)) out.push(detail(k, "extra_forbidden"));
  }
  for (const [k, ok] of Object.entries(fields)) {
    if (!(k in obj)) out.push(detail(k, "missing"));
    else if (!ok(obj[k])) out.push(detail(k, "invalid_value"));
  }
  return out;
}

export const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Rate-limit step; `limiterFor` receives the configured per-hour demo limit. */
export function rateLimit(
  req: Request,
  limiterFor: (limitPerHour: number) => Limiter,
): Response | null {
  const env = serverEnv();
  if (!env.ok) return resultError(env);
  const verdict = limiterFor(env.data.demoRateLimitPerHour).check(
    clientKey(req.headers, env.data.trustProxy),
    Date.now(),
  );
  if (verdict.ok) return null;
  return fixed(429, "rate_limited", [], { "retry-after": String(verdict.retryAfterSeconds) });
}

/**
 * POST preamble in the required order: guard -> content-type -> rate limit -> capped
 * body. Returns the parsed JSON body, or a Response to send as is.
 */
export async function postPreamble(
  req: Request,
  limiterFor: (limitPerHour: number) => Limiter,
): Promise<unknown | Response> {
  const g = await guard();
  if (!g.ok) return resultError(g);
  // Requiring JSON forces a CORS preflight cross-site; no CORS headers are ever sent.
  const type = (req.headers.get("content-type") ?? "").split(";")[0]?.trim().toLowerCase();
  if (type !== "application/json") return fixed(415, "unsupported_media_type");
  const limited = rateLimit(req, limiterFor);
  if (limited) return limited;
  const body = await readCappedJson(req, 1024);
  return body.ok ? body.data : resultError(body);
}
