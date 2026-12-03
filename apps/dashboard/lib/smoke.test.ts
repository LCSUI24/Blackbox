import { expect, test } from "vitest";

// Keeps `vitest run` non-empty until the lib/*.test.ts suites land.
test("vitest runs", () => {
  expect(1 + 1).toBe(2);
});
