import { defineConfig, devices } from "@playwright/test";

const PORT = 8123;
const DATABASE =
  process.env.ALE_TEST_DATABASE_URL ?? "postgresql+psycopg://ale:ale@localhost:5432/ale_test";

export default defineConfig({
  testDir: "e2e",
  // The tests share one database, which is emptied when the server starts.
  workers: 1,
  forbidOnly: !!process.env.CI,
  use: { baseURL: `http://localhost:${PORT}`, locale: "fa-IR", timezoneId: "Asia/Tehran", actionTimeout: 5_000 },
  projects: [{ name: "chromium", use: devices["Desktop Chrome"] }],
  webServer: {
    command: [
      "uv run alembic downgrade base",
      "uv run alembic upgrade head",
      `uv run uvicorn ale.api.app:app --port ${PORT}`,
    ].join(" && "),
    cwd: "..",
    env: { ALE_DATABASE_URL: DATABASE, ALE_STATIC_DIR: "frontend/dist" },
    url: `http://localhost:${PORT}/api/health`,
  },
});
