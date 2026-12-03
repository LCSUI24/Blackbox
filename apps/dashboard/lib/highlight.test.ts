import { readFileSync } from "node:fs";
import fc from "fast-check";
import { describe, expect, it } from "vitest";
import { tokenizePython } from "./highlight";

// The real checkout_v1 template, rendered the way render() does for the flagship fixture.
function checkoutTest(): string {
  const src = readFileSync(new URL("../../../services/api/api/checkout_v1.py", import.meta.url), "utf8");
  const tpl = src.split("TEMPLATE = string.Template('''\\\n")[1].split("''')")[0];
  const f: Record<string, number> = { initial_balance: 500_000, amount: 150_000, initial_orders: 0 };
  return tpl.replace(/\$(\w+)/g, (_, k: string) => String(f[k]));
}

describe("tokenizePython", () => {
  // Feature: ui-redesign, Property 3: Tokenizer round trip. Validates: Requirements 4.3
  it("concatenates back to the input with no empty token", () => {
    fc.assert(
      fc.property(fc.string({ unit: "binary" }), (s) => {
        const tokens = tokenizePython(s);
        expect(tokens.map((t) => t.text).join("")).toBe(s);
        expect(tokens.every((t) => t.text.length > 0)).toBe(true);
      }),
      { numRuns: 100 },
    );
  });

  it("tags keywords, strings and numbers in the real checkout_v1 test", () => {
    const code = checkoutTest();
    expect(code).toContain("AMOUNT = 150000");
    const tokens = tokenizePython(code);
    expect(tokens.map((t) => t.text).join("")).toBe(code);
    expect(tokens).toContainEqual({ kind: "kw", text: "def" });
    expect(tokens).toContainEqual({ kind: "kw", text: "import" });
    expect(tokens).toContainEqual({ kind: "str", text: '"/checkout"' });
    expect(tokens).toContainEqual({ kind: "num", text: "150000" });
  });

  it("tags a comment", () => {
    // The checkout_v1 template has no comment line, so this one is appended.
    const tokens = tokenizePython(`${checkoutTest()}# keeps balance\n`);
    expect(tokens).toContainEqual({ kind: "com", text: "# keeps balance" });
  });
});
