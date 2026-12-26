import { expect, test } from '@playwright/test'

// The server hands out the built web app itself (docs/HOSTING.md). Open it
// there, not through the dev server, and make sure the page policy lets
// everything it needs through: styles, drawn images and the live feed.
const served = 'http://127.0.0.1:8091'
const run = Date.now().toString(36)

test('the server serves the whole game on one address', async ({ page, request }) => {
  const root = await request.get(served, { headers: { Accept: 'text/html' } })
  test.skip(!(await root.text()).includes('<div id="root">'), 'web-ui/dist has not been built')

  const blocked: string[] = []
  page.on('console', message => {
    if (/Content Security Policy/i.test(message.text())) blocked.push(message.text())
  })
  const feed = page.waitForEvent('websocket')

  await page.goto(`${served}/promoter/roster`)
  await expect(page).toHaveURL(/\/login/)
  await page.getByRole('button', { name: 'Register' }).click()
  await page.getByPlaceholder('Email').fill(`served${run}@example.test`)
  await page.getByPlaceholder('Username').fill(`served${run}`)
  await page.getByPlaceholder('Password').fill('Secret-pass-123')
  await page.getByRole('button', { name: 'Create Account' }).click()
  await expect(page).not.toHaveURL(/\/login/)

  await page.goto(`${served}/setup`)
  const newWorld = page.getByRole('tab', { name: 'New world' })
  if (await newWorld.isVisible()) await newWorld.click()
  await page.getByLabel('World Name').fill(`Served World ${run}`)
  await page.getByText('Promoter Mode').click()
  await page.getByPlaceholder('e.g. Apex Pro Wrestling').fill(`Served ${run}`)
  await page.getByRole('button', { name: 'Start as Promoter' }).click()
  await expect(page.getByRole('heading', { level: 1, name: `Served ${run}` })).toBeVisible()
  expect((await feed).url()).toMatch(/^ws:\/\/127\.0\.0\.1:8091\/ws\//)

  // A reload on an inner page still finds the app.
  await page.reload()
  await expect(page.getByRole('heading', { level: 1, name: `Served ${run}` })).toBeVisible()
  expect(blocked).toEqual([])
})
