import { describe, expect, it } from "vitest";
import { readCappedJson } from "./body";

/** A body stream that serves `chunks` and records pulls and cancellation. */
function tracked(chunks: Uint8Array[]) {
  const state = { pulls: 0, cancelled: false };
  const stream = new ReadableStream<Uint8Array>(
    {
      pull(ctrl) {
        state.pulls++;
        const next = chunks.shift();
        if (next) ctrl.enqueue(next);
        else ctrl.close();
      },
      cancel() {
        state.cancelled = true;
      },
    },
    { highWaterMark: 0 },
  );
  return { stream, state };
}

function post(body: ReadableStream<Uint8Array>, headers: Record<string, string> = {}) {
  // duplex is required by undici for stream bodies but missing from the DOM RequestInit type.
  const init = { method: "POST", body, headers, duplex: "half" } as RequestInit;
  return new Request("http://bff.test/api/demo/trigger", init);
}

const enc = new TextEncoder();
// A JSON string literal of exactly `n` bytes.
const jsonOfSize = (n: number) => enc.encode(`"${"a".repeat(n - 2)}"`);

describe("readCappedJson", () => {
  it("refuses a declared Content-Length of 1025 without reading", async () => {
    const { stream, state } = tracked([jsonOfSize(10)]);
    const res = await readCappedJson(post(stream, { "content-length": "1025" }));
    expect(res).toMatchObject({ ok: false, status: 413 });
    expect(res.ok || res.error.code).toBe("payload_too_large");
    expect(state.pulls).toBe(0);
  });

  it("cancels an undeclared stream once it passes 1 KiB", async () => {
    const big = jsonOfSize(2048);
    const { stream, state } = tracked([big.slice(0, 600), big.slice(600, 1200), big.slice(1200)]);
    const res = await readCappedJson(post(stream));
    expect(res).toMatchObject({ ok: false, status: 413 });
    expect(state.cancelled).toBe(true);
    expect(state.pulls).toBe(2); // the third chunk is never requested
  });

  it("accepts exactly 1024 bytes", async () => {
    const { stream } = tracked([jsonOfSize(1024)]);
    const res = await readCappedJson(post(stream));
    expect(res).toEqual({ ok: true, data: "a".repeat(1022) });
  });
});
