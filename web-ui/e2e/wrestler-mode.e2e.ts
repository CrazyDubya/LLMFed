import { addDays, seedWrestlerWorld } from './fixtures/api'
import { authenticatePage, expect, test } from './fixtures/test'

test('wrestler career loads stats, trains a skill, and navigates career tabs', async ({ page, request }) => {
  const start = Date.now()
  const seeded = await seedWrestlerWorld(request, { prefix: 'wrestler' })
  expect(Date.now() - start, 'API seeding should finish quickly').toBeLessThan(5_000)

  await authenticatePage(page, {
    token: seeded.account.token,
    worldId: seeded.world.id,
    player: seeded.player,
  })

  // /play resolves to WrestlerDashboard for wrestler players.
  await page.goto('/play')
  await expect(page.getByRole('heading', { level: 1, name: seeded.wrestlerName })).toBeVisible()
  const header = page.getByText(/Wrestler Mode \| \d{4}-\d{2}-\d{2}/)
  await expect(header).toBeVisible()
  const initialDate = /(\d{4}-\d{2}-\d{2})/.exec(await header.innerText())![1]

  // Stats tab renders real backend wrestler attributes and character details.
  await expect(page.getByRole('heading', { name: 'In-Ring Abilities' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Character & Presence' })).toBeVisible()
  await expect(page.getByText('Relentless Technician')).toBeVisible()

  // Train tab submits a real training action and advances the game day.
  await page.getByRole('tab', { name: 'Train' }).click()
  await expect(page.getByRole('heading', { name: 'Training Session' })).toBeVisible()
  await page.getByLabel('Stat to train').selectOption('stamina')
  await page.getByRole('button', { name: 'Train!' }).click()
  await expect(page.getByText(`Wrestler Mode | ${addDays(initialDate, 1)}`)).toBeVisible({ timeout: 30_000 })

  // Career tab loads the Career Hub dossier, schedule, promo studio, and goals without error alerts.
  await page.getByRole('tab', { name: 'Career' }).click()
  await expect(page.getByRole('heading', { name: 'Career Dossier' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Upcoming Schedule' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Promo Studio' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Career goals' })).toBeVisible()

  // World tab loads federations and recent events.
  await page.getByRole('tab', { name: 'World' }).click()
  await expect(page.getByRole('heading', { name: 'Federations' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Recent Events' })).toBeVisible()

  // Direct /wrestler route renders cleanly.
  await page.goto('/wrestler')
  await expect(page.getByRole('heading', { level: 1, name: seeded.wrestlerName })).toBeVisible()
})
