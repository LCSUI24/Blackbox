import { describe, expect, it } from "vitest";
import { OVERFLOW_KEY, SHARED_KEY, clientKey, createLimiter } from "./ratelimit";

const HOUR = 60 * 60 * 1000;

describe("createLimiter", () => {
  it("refuses the 21st request in an hour with Retry-After, then reopens", () => {
    const lim = createLimiter({ limit: 20, windowMs: HOUR });
    for (let i = 0; i < 20; i++) expect(lim.check("ip", i * 1000)).toEqual({ ok: true });
    // Oldest hit at t=0 expires at t=HOUR, so 30 min before that is 1800 s.
    expect(lim.check("ip", HOUR / 2)).toEqual({ ok: false, retryAfterSeconds: 1800 });
    expect(lim.check("other", HOUR / 2)).toEqual({ ok: true });
    expect(lim.check("ip", HOUR + 1)).toEqual({ ok: true });
  });

  it("sweeps expired keys when the map is full", () => {
    const lim = createLimiter({ limit: 20, windowMs: HOUR });
    for (let i = 0; i < 10_000; i++) lim.check(`k${i}`, 0);
    expect(lim.size()).toBe(10_000);
    expect(lim.check("new", HOUR + 1)).toEqual({ ok: true });
    expect(lim.size()).toBe(1);
  });

  it("puts a new key in the overflow bucket when nothing has expired", () => {
    const lim = createLimiter({ limit: 1, windowMs: HOUR });
    for (let i = 0; i < 10_000; i++) lim.check(`k${i}`, 0);
    expect(lim.check("a", 1)).toEqual({ ok: true });
    // "b" shares the overflow bucket that "a" already used up.
    expect(lim.check("b", 2).ok).toBe(false);
    expect(lim.check(OVERFLOW_KEY, 3).ok).toBe(false);
    expect(lim.size()).toBe(10_001);
    for (let i = 0; i < 50; i++) lim.check(`more${i}`, 4);
    expect(lim.size()).toBeLessThanOrEqual(10_001);
  });
});

describe("clientKey", () => {
  const h = new Headers({ "x-forwarded-for": "1.1.1.1, 2.2.2.2 , 3.3.3.3" });

  it("ignores X-Forwarded-For when the proxy is untrusted", () => {
    expect(clientKey(h, false)).toBe(SHARED_KEY);
  });

  it("takes only the rightmost entry when trusted", () => {
    expect(clientKey(h, true)).toBe("3.3.3.3");
    expect(clientKey(new Headers(), true)).toBe(SHARED_KEY);
  });
});
