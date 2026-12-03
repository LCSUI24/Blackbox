// Capped JSON body reader for BFF POST routes (Req 19.9, 23.1).

import type { Result } from "@/lib/types";

type BodyResult = Result<unknown>;

const TOO_LARGE: BodyResult = {
  ok: false,
  status: 413,
  error: { code: "payload_too_large", message: "Request body too large", details: [] },
};

const INVALID_JSON: BodyResult = {
  ok: false,
  status: 422,
  error: {
    code: "validation_error",
    message: "Request validation failed",
    details: [{ event_index: null, field: null, reason: "invalid_json" }],
  },
};

/**
 * Read a JSON body of at most `maxBytes`. A declared Content-Length above the cap is
 * refused before reading; otherwise the stream is counted and cancelled past the cap.
 * Error bodies never contain request values.
 */
export async function readCappedJson(req: Request, maxBytes = 1024): Promise<BodyResult> {
  const declared = req.headers.get("content-length");
  if (declared !== null && Number(declared) > maxBytes) return TOO_LARGE;

  const chunks: Uint8Array[] = [];
  let total = 0;
  if (req.body) {
    const reader = req.body.getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > maxBytes) {
        await reader.cancel();
        return TOO_LARGE;
      }
      chunks.push(value);
    }
  }

  const bytes = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    bytes.set(c, offset);
    offset += c.byteLength;
  }
  try {
    return { ok: true, data: JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)) };
  } catch {
    return INVALID_JSON;
  }
}
