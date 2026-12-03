import { fileURLToPath } from "node:url";

import { configDefaults, defineConfig } from "vitest/config";

const root = fileURLToPath(new URL("./", import.meta.url));

export default defineConfig({
  resolve: {
    alias: [
      // "server-only" throws outside a React Server bundle; tests import server modules directly.
      { find: /^server-only$/, replacement: `${root}test/server-only.ts` },
      { find: /^@\//, replacement: root },
    ],
  },
  test: {
    exclude: [...configDefaults.exclude, "e2e/**", ".next/**"],
  },
});
