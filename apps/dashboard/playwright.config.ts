import { defineConfig, devices } from "@playwright/test";

// Runs against an already running stack (`docker compose up`); it starts no server itself.
export default defineConfig({
  testDir: "./e2e",
  workers: 1, // the demo service allows one trigger at a time (429 otherwise)
  retries: 0,
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
