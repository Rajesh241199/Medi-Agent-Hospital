import {
  expect,
  test,
} from '@playwright/test'


test.describe('Hospital frontend foundation', () => {

  test(
    'login page renders successfully',
    async ({ page }) => {

      await page.goto('/')

      await expect(page).toHaveURL(
        /\/login$/,
      )

      await expect(
        page.getByRole('heading', {
          name: 'Welcome back',
        }),
      ).toBeVisible()
    },
  )


  test(
    'frontend proxy connects to local FastAPI',
    async ({ request }) => {

      const response = await request.get(
        '/ready',
      )

      expect(response.status()).toBe(200)

      const readiness = await response.json()

      expect(readiness.status).toBe('ready')

      expect(readiness.deployment).toBe('local')

      expect(readiness.poc_mode).toBe(true)

      expect(
        readiness.services.postgresql,
      ).toBe('available')

      expect(
        readiness.services.ollama,
      ).toBe('model_available')
    },
  )


  test(
    'all protected workspaces reject anonymous access',
    async ({ page }) => {

      for (const route of [

        '/management',

        '/doctor',

        '/clinical',

        '/reception',

        '/kiosk',

      ]) {

        await page.goto(route)

        await expect(page).toHaveURL(
          /\/login$/,
        )
      }
    },
  )


  test(
    'staff and kiosk login modes remain separate',
    async ({ page }) => {

      await page.goto('/login')

      await expect(
        page.getByLabel('Staff username'),
      ).toBeVisible()

      await page.getByRole('button', {
        name: 'Patient Kiosk',
        exact: true,
      }).click()

      await expect(
        page.getByLabel('Kiosk code'),
      ).toBeVisible()

      await page.getByRole('button', {
        name: 'Hospital Staff',
        exact: true,
      }).click()

      await expect(
        page.getByLabel('Staff username'),
      ).toBeVisible()
    },
  )

})


const accounts = [

  {
    role: 'administrator',
    username: 'demo_admin',
    passwordEnv: 'DEMO_ADMIN_PASSWORD',
    path: '/management',
    heading: 'Hospital Command Center',
    kiosk: false,
  },

  {
    role: 'doctor',
    username: 'doctor01',
    passwordEnv: 'DEMO_DOCTOR_PASSWORD',
    path: '/doctor',
    heading: 'Doctor Workspace',
    kiosk: false,
  },

  {
    role: 'clinical assistant',
    username: 'assistant01',
    passwordEnv: 'DEMO_ASSISTANT_PASSWORD',
    path: '/clinical',
    heading: 'Clinical Assistant Workspace',
    kiosk: false,
  },

  {
    role: 'receptionist',
    username: 'demo_receptionist',
    passwordEnv: 'DEMO_RECEPTION_PASSWORD',
    path: '/reception',
    heading: 'Reception Workspace',
    kiosk: false,
  },

  {
    role: 'patient kiosk',
    username: 'KIOSK-01',
    passwordEnv: 'DEMO_KIOSK_PASSWORD',
    path: '/kiosk',
    heading: 'Patient Self-Service',
    kiosk: true,
  },

]


for (const account of accounts) {

  test(
    `${account.role} authentication and workspace access`,

    async ({ page }) => {

      const password =
        process.env[account.passwordEnv]

      test.skip(
        !password,
        'Temporary demo credential not supplied.',
      )

      await page.goto('/login')

      if (account.kiosk) {

        await page.getByRole('button', {
          name: 'Patient Kiosk',
          exact: true,
        }).click()
      }

      await page.getByLabel(

        account.kiosk
          ? 'Kiosk code'
          : 'Staff username',

      ).fill(account.username)

      await page.getByLabel(
        'Password',
        { exact: true },
      ).fill(password ?? '')

      await page.getByRole('button', {
        name: 'Sign in securely',
        exact: true,
      }).click()

      await expect(page).toHaveURL(
        new RegExp(`${account.path}$`),
      )

      await expect(
        page.getByRole('heading', {
          name: account.heading,
          exact: true,
        }),
      ).toBeVisible()

      if (account.role === 'doctor') {

        // Attempt client-side navigation without
        // refreshing the in-memory authentication state.

        await page.evaluate(() => {

          window.history.pushState(
            {},
            '',
            '/management',
          )

          window.dispatchEvent(
            new PopStateEvent('popstate'),
          )
        })

        await expect(page).toHaveURL(
          /\/doctor$/,
        )
      }

      await page.getByRole('button', {
        name: 'Sign out',
        exact: true,
      }).click()

      await expect(page).toHaveURL(
        /\/login$/,
      )

      await page.goto(account.path)

      await expect(page).toHaveURL(
        /\/login$/,
      )
    },
  )
}