import { defineConfig, devices } from '@playwright/test'

// Browser tests for whole journeys through the app, run against a real
// backend (with the fake LLM, so nothing is billed) and the Vite dev server.
// The backend gets a fresh SQLite database on every run.
const python = process.env.E2E_PYTHON ?? 'python'
const dbPath = process.env.E2E_DB_PATH ?? '/tmp/llmfed-e2e.db'
const chromiumExecutablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH

export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.e2e.ts',
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  forbidOnly: !!process.env.CI,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:3000',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        ...(chromiumExecutablePath ? { launchOptions: { executablePath: chromiumExecutablePath } } : {}),
      },
    },
  ],
  webServer: [
    {
      command: `rm -f ${dbPath} && ${python} -m alembic upgrade head && ${python} -m uvicorn api_gateway.main:app --host 127.0.0.1 --port 8091`,
      cwd: '..',
      url: 'http://127.0.0.1:8091/health',
      env: {
        DATABASE_URL: `sqlite+aiosqlite:///${dbPath}`,
        LLMFED_LLM_PROVIDER: 'fake',
        AUTH_REGISTER_RATE_LIMIT: '100/minute',
        AUTH_LOGIN_RATE_LIMIT: '100/minute',
        AUTH_REFRESH_RATE_LIMIT: '100/minute',
      },
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: 'npx vite --host 127.0.0.1 --port 3000 --strictPort',
      url: 'http://127.0.0.1:3000',
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
})
