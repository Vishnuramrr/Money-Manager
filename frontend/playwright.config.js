import { defineConfig, devices } from '@playwright/test';

const python = process.env.SMART_FINANCE_TEST_PYTHON ||
  (process.platform === 'win32' ? '..\\.venv\\Scripts\\python.exe' : '../.venv/bin/python');

export default defineConfig({
  testDir: './tests',
  workers: 1,
  use: {
    ...devices['Desktop Edge'],
    channel: 'msedge',
    baseURL: 'http://127.0.0.1:5173',
  },
  webServer: [
    {
      command: '"' + python + '" -B browser_server.py',
      url: 'http://127.0.0.1:8018/api/profile',
      reuseExistingServer: false,
    },
    {
      command: 'npm run dev',
      env: { VITE_API_URL: 'http://127.0.0.1:8018/api' },
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: false,
    },
  ],
});
