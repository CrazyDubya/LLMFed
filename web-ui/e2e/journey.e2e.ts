import { expect, test, type Page } from '@playwright/test'

// One promoter's first weeks in a shared world, then a second player joining
// it from an invite: register, start the world, sign talent, book a show,
// let Draft my card fill it, run the show, watch it, and invite a rival.

const run = Date.now().toString(36)

async function register(page: Page, name: string) {
  await page.getByRole('button', { name: 'Register' }).click()
  await page.getByPlaceholder('Email').fill(`${name}@example.test`)
  await page.getByPlaceholder('Username').fill(name)
  await page.getByPlaceholder('Password').fill('Secret-pass-123')
  await page.getByRole('button', { name: 'Create Account' }).click()
}

async function gameDate(page: Page): Promise<string> {
  const header = page.getByText(/Promoter Mode \| \d{4}-\d{2}-\d{2}/)
  await expect(header).toBeVisible()
  return /(\d{4}-\d{2}-\d{2})/.exec(await header.innerText())![1]
}

function addDays(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

test('a promoter books and runs a show, then a rival joins from an invite', async ({ page, browser }) => {
  const host = `host${run}`

  // Register and start a shared world as a promoter.
  await page.goto('/login')
  await register(page, host)
  await expect(page).toHaveURL(/\/setup/)
  const newWorld = page.getByRole('tab', { name: 'New world' })
  if (await newWorld.isVisible()) await newWorld.click()
  await page.getByLabel('World Name').fill(`E2E World ${run}`)
  await page.getByLabel('Shared world').check()
  await page.getByText('Promoter Mode').click()
  await page.getByPlaceholder('e.g. Apex Pro Wrestling').fill(`Apex ${run}`)
  await page.getByRole('button', { name: 'Start as Promoter' }).click()
  await expect(page).toHaveURL(/\/promoter/)
  await expect(page.getByRole('heading', { level: 1, name: `Apex ${run}` })).toBeVisible()

  // A new promotion starts with nobody under contract: sign four free agents.
  await page.goto('/promoter/free-agents')
  const signed: string[] = []
  for (let i = 0; i < 4; i++) {
    const row = page.getByRole('row').filter({ has: page.getByRole('button', { name: 'Sign' }) }).first()
    const name = (await row.getByRole('rowheader').first().innerText()).trim()
    const before = await gameDate(page)
    await row.getByRole('button', { name: 'Sign' }).click()
    // Signing takes the day; wait for the date to move before the next one.
    await expect(page.getByText(`Promoter Mode | ${addDays(before, 1)}`)).toBeVisible()
    await expect(page.getByRole('rowheader', { name, exact: true })).toHaveCount(0)
    signed.push(name)
  }
  await page.goto('/promoter/roster')
  for (const name of signed) await expect(page.getByText(name, { exact: true }).first()).toBeVisible()

  // Book a show three days out.
  await page.goto('/promoter/shows')
  const today = await gameDate(page)
  const showDate = addDays(today, 3)
  const showName = `Night ${run}`
  await page.getByLabel('Show name').fill(showName)
  await page.locator('#show-date').fill(showDate)
  await page.getByRole('button', { name: 'Book New Show' }).click()
  const booked = page.getByRole('status').filter({ hasText: `Booked ${showName}.` })
  await expect(booked).toBeVisible()
  await booked.getByRole('link', { name: 'Build Card' }).click()
  await expect(page).toHaveURL(/\/show\/[^/]+\/book$/)
  const showId = /\/show\/([^/]+)\/book$/.exec(page.url())![1]

  // Let the booker draft the card, then book it as drafted.
  const draft = page.getByRole('region', { name: 'Draft my card' })
  await draft.getByRole('button', { name: 'Draft my card' }).click()
  await expect(draft.getByRole('button', { name: 'Book this card' })).toBeVisible()
  await draft.getByRole('button', { name: 'Book this card' }).click()
  await expect(draft.getByRole('button', { name: 'Book this card' })).toHaveCount(0)

  // Run the world past the show and watch it.
  await page.goto('/promoter')
  await page.getByRole('button', { name: 'Next Week' }).click()
  await expect(page.getByText(`Promoter Mode | ${addDays(today, 7)}`)).toBeVisible({ timeout: 60_000 })
  await page.goto(`/show/${showId}`)
  await expect(page.getByRole('heading', { level: 1, name: showName })).toBeVisible()
  // The show ran: it has a rating and a gate, and nothing on it waits to be simulated.
  await expect(page.getByText(/Rating: .+ \| Attendance: /)).toBeVisible()
  await expect(page.getByText('Awaiting simulation...')).toHaveCount(0)

  // Invite a second promoter.
  await page.goto('/promoter/world')
  await page.getByLabel('Invite type').selectOption({ label: 'To play' })
  await page.getByRole('button', { name: 'New invite' }).click()
  const copyButton = page.getByRole('list', { name: 'Invites' }).getByRole('button', { name: /^Copy link for invite / }).first()
  await expect(copyButton).toBeVisible()
  const code = /^Copy link for invite (\S+)$/.exec((await copyButton.getAttribute('aria-label'))!)![1]

  // The rival registers from the invite link and takes over a promotion.
  const rivalContext = await browser.newContext()
  const rival = await rivalContext.newPage()
  const rivalName = `rival${run}`
  await rival.goto(`/join/${code}`)
  await expect(rival).toHaveURL(/\/login/)
  await register(rival, rivalName)
  await expect(rival).toHaveURL(new RegExp(`/join/${code}`))
  const form = rival.getByRole('form', { name: `Join E2E World ${run}` })
  await form.getByLabel('Run a promotion').check()
  await form.locator('#join-name').fill(`Rival ${run}`)
  await form.getByRole('button', { name: 'Join world' }).click()
  await expect(rival).toHaveURL(/\/promoter/)
  await expect(rival.getByRole('heading', { level: 1, name: `Rival ${run}` })).toBeVisible()
  await rivalContext.close()
})
