/// <reference lib="dom" />
import { expect, test, type Page } from '@playwright/test'

// The franchise desk, skipping ahead and the Eras screens on an iPhone-sized
// touch screen: nothing may stick out sideways, and the whole trip has to work.

test.use({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true })

const run = Date.now().toString(36)

/** Nothing on this screen is wider than the phone. Keeps a picture when E2E_SHOTS names a folder. */
async function fits(page: Page, name: string) {
  if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.jpg`, quality: 50, scale: 'css', fullPage: true })
  const wide = await page.evaluate(() => {
    const edge = document.documentElement.clientWidth + 1
    if (document.documentElement.scrollWidth <= edge) return []
    return [...document.querySelectorAll('main *, body *')].filter(el => el.getBoundingClientRect().right > edge)
      .slice(0, 5).map(el => `${el.tagName} ${(el as HTMLElement).innerText?.slice(0, 60) ?? ''}`)
  })
  expect(wide, `${name} is wider than the phone`).toEqual([])
}

test('a promoter hands over, skips ahead and plays an era from a phone', async ({ page }) => {
  test.setTimeout(300_000)
  const name = `phone${run}`
  await page.goto('/login')
  await page.getByRole('button', { name: 'Register' }).click()
  await page.getByPlaceholder('Email').fill(`${name}@example.test`)
  await page.getByPlaceholder('Username').fill(name)
  await page.getByPlaceholder('Password').fill('Secret-pass-123')
  await page.getByRole('button', { name: 'Create Account' }).click()
  await expect(page).toHaveURL(/\/setup/)
  const newWorld = page.getByRole('tab', { name: 'New world' })
  if (await newWorld.isVisible()) await newWorld.click()
  await page.getByLabel('World Name').fill(`Phone World ${run}`)
  await page.getByText('Promoter Mode').click()
  await page.getByPlaceholder('e.g. Apex Pro Wrestling').fill(`Harbor ${run}`)
  await page.getByRole('button', { name: 'Start as Promoter' }).click()
  await expect(page).toHaveURL(/\/promoter/)

  // The franchise desk: turn autopilot on, change what matters, queue a move.
  await page.goto('/promoter/franchise')
  await expect(page.getByTestId('franchise')).toBeVisible()
  await fits(page, '1-franchise')
  await page.getByRole('button', { name: 'Always', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Always', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('slider', { name: 'Young talent' }).fill('9')
  await page.getByRole('button', { name: 'Save guidance' }).click()
  await expect(page.getByText('Saved.')).toBeVisible()
  const move = page.getByLabel('Plan a move')
  await move.selectOption({ index: 1 })
  await fits(page, '2-queue')
  await page.getByRole('combobox', { name: 'Who', exact: true }).selectOption({ index: 1 })
  await page.getByRole('button', { name: 'Add to the queue' }).click()
  await expect(page.getByRole('list', { name: 'Planned moves' }).getByRole('listitem')).toHaveCount(1)

  // Skip ahead, then stop it and read the catch-up.
  await page.getByRole('button', { name: /^Skip to \d{4}$/ }).click()
  await expect(page.getByText(/Day [1-9]\d* of \d+/)).toBeVisible({ timeout: 60_000 })
  await fits(page, '3-skipping')
  await expect(page.getByText(/Day ([3-9]\d|\d{3}) of \d+/)).toBeVisible({ timeout: 120_000 })
  await page.getByRole('button', { name: 'Stop after today' }).click()
  const catchUp = page.getByTestId('catch-up')
  await expect(catchUp).toBeVisible({ timeout: 60_000 })
  await catchUp.locator('summary').first().click()
  await page.getByTestId('franchise').locator('details').first().click()
  await fits(page, '4-catch-up')

  // A long run, through a couple of generations.
  await page.goto('/promoter/eras')
  await page.getByLabel('Seasons to play').selectOption('100')
  await page.getByLabel('When my franchise changes hands').uncheck()
  await fits(page, '5-eras-start')
  await page.getByRole('button', { name: 'Copy this world' }).click()
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Play on' })).toBeVisible({ timeout: 90_000 })
  await fits(page, '6-eras-houses')
  for (const [i, view] of ['Seasons', 'Generations', 'Eras', 'Laws and records', 'Legends', 'Wishes', 'Trouble'].entries()) {
    await page.getByRole('group', { name: 'What to read' }).getByRole('button', { name: view, exact: true }).click()
    await expect(page.getByText('Turning the pages…')).toHaveCount(0)
    const first = page.locator('section[aria-labelledby="history-heading"] details').first()
    if (await first.isVisible()) await first.locator('summary').first().click()
    await fits(page, `7-${i + 1}-${view.toLowerCase().replaceAll(' ', '-')}`)
  }

  // Write the will and the note, if there's someone to leave it to.
  const estate = page.getByRole('region', { name: /^Who follows you at / })
  await expect(estate).toBeVisible()
  const heir = estate.getByRole('radio').first()
  if (await heir.isVisible()) {
    await heir.check()
    await fits(page, '8-will')
  }

  // Come back into a full world as whoever runs the house now.
  await page.getByRole('button', { name: 'Make that world' }).click()
  await expect(page.getByText(/is ready, and it's listed above/)).toBeVisible({ timeout: 60_000 })
  await fits(page, '9-worlds')
  await page.getByRole('button', { name: /^Open .*the long run/ }).click()
  // The franchise still answers to the same player, a hundred years on.
  await expect(page.getByText(/21\d\d-01-01/).first()).toBeVisible({ timeout: 30_000 })
  await fits(page, '10-back-in')
})
  await page.getByRole('link', { name: 'your worlds' }).click()
  await expect(page).toHaveURL(/\/setup/)
  await expect(page.getByText(/the long run, 2\d{3}/).first()).toBeVisible()
  await fits(page, '9-your-worlds')
})
