// In-process sliding-window rate limiter for the BFF routes (Req 19.3, 19.4, 19.10, 19.11).
// shortcut: the limiter is in-process per dashboard replica; move it to shared storage if the dashboard scales out.

export type LimitResult = { ok: true } | { ok: false; retryAfterSeconds: number };

export type Limiter = {
  check(key: string, now: number): LimitResult;
  /** Number of client keys currently held (for tests). */
  size(): number;
};

export const OVERFLOW_KEY = "overflow";
export const SHARED_KEY = "shared";

export function createLimiter({
  limit,
  windowMs,
  maxKeys = 10_000,
}: {
  limit: number;
  windowMs: number;
  maxKeys?: number;
}): Limiter {
  const hits = new Map<string, number[]>();

  const live = (stamps: number[], now: number) => stamps.filter((t) => t > now - windowMs);

  function sweep(now: number): void {
    for (const [key, stamps] of hits) {
      const kept = live(stamps, now);
      if (kept.length === 0) hits.delete(key);
      else hits.set(key, kept);
    }
  }

  return {
    check(key, now) {
      let bucket = key;
      if (!hits.has(bucket) && hits.size >= maxKeys) {
        sweep(now);
        if (hits.size >= maxKeys) bucket = OVERFLOW_KEY;
      }
      const stamps = live(hits.get(bucket) ?? [], now);
      if (stamps.length >= limit) {
        hits.set(bucket, stamps);
        const oldest = stamps[0] ?? now;
        return {
          ok: false,
          retryAfterSeconds: Math.max(1, Math.ceil((oldest + windowMs - now) / 1000)),
        };
      }
      stamps.push(now);
      hits.set(bucket, stamps);
      return { ok: true };
    },
    size: () => hits.size,
  };
}

/**
 * Client key for the limiters. X-Forwarded-For is read only when trusted, and then
 * only its rightmost entry: that is correct behind exactly one proxy that appends or
 * overwrites the header. Otherwise every request shares one bucket, because Next.js
 * route handlers do not expose the connection peer address.
 */
export function clientKey(headers: Headers, trustProxy: boolean): string {
  if (!trustProxy) return SHARED_KEY;
  const entries = (headers.get("x-forwarded-for") ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
  return entries.at(-1) ?? SHARED_KEY;
}

const HOUR_MS = 60 * 60 * 1000;
let demo: Limiter | null = null;

/**
 * Process-wide demo limiter. Created lazily with the configured per-hour limit
 * (`DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR`, read by the caller through `serverEnv()`
 * at request time) so this module never reads env at load time (Req 9.11).
 */
export function demoLimiter(limitPerHour = 20): Limiter {
  demo ??= createLimiter({ limit: limitPerHour, windowMs: HOUR_MS });
  return demo;
}

export const pollLimiter: Limiter = createLimiter({ limit: 120, windowMs: 60 * 1000 });
