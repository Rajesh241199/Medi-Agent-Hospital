import {
  defineConfig,
  devices,
} from '@playwright/test'

export default defineConfig({

  testDir: './e2e',

  testMatch: '**/*.e2e.ts',

  fullyParallel: false,

  workers: 1,

  retries: 0,

  timeout: 60000,

  expect: {
    timeout: 15000,
  },

  reporter: 'list',

  use: {

    baseURL: 'http://127.0.0.1:5173',

    headless: true,

    screenshot: 'off',

    video: 'off',

    trace: 'off',

    ignoreHTTPSErrors: false,
  },

  projects: [

    {
      name: 'chromium',

      use: {
        ...devices['Desktop Chrome'],
      },
    },

  ],
})