import { advanceWorld, bookMatch, seedPromoterWorld } from './fixtures/api'
import { authenticatePage, expect, test } from './fixtures/test'

test('promoter adds an angle, reorders segments, persists edits, and simulates the show', async ({ page, request }) => {
  const start = Date.now()
  const seeded = await seedPromoterWorld(request, {
    prefix: 'card',
    rosterSize: 4,
    withShow: 'upcoming',
  })
  expect(Date.now() - start, 'API seeding should finish quickly').toBeLessThan(5_000)

  const show = seeded.show!
  await bookMatch(request, seeded.account.token, show.id, {
    participant_ids: [seeded.roster[0].id, seeded.roster[1].id],
    planned_winner_id: seeded.roster[0].id,
  })

  await authenticatePage(page, {
    token: seeded.account.token,
    worldId: seeded.world.id,
    player: seeded.player,
  })

  await page.goto(`/show/${show.id}/book`)
  await expect(page.getByRole('heading', { level: 1, name: `Card Builder: ${show.name}` })).toBeVisible()
  await expect(page.getByText('1 segments booked')).toBeVisible()

  // Add a backstage confrontation angle between the remaining two signed wrestlers.
  await page.getByRole('button', { name: '+ Add Promo Segment' }).click()
  await page.locator('#segment-kind').selectOption('backstage')
  await page.locator('#segment-speaker').selectOption(seeded.roster[2].id)
  await page.locator('#segment-target').selectOption(seeded.roster[3].id)
  await page.getByRole('button', { name: 'Book Segment' }).click()

  await expect(page.getByText('2 segments booked')).toBeVisible()
  const moveUpButtons = page.getByRole('button', { name: /^Move .+ up$/ })
  await expect(moveUpButtons).toHaveCount(2)

  // Move the newly booked angle (#2) above the match (#1).
  await moveUpButtons.nth(1).click()
  await expect(page.locator('span:text-is("#1")').locator('..').getByText('backstage', { exact: true })).toBeVisible()

  // Reload to verify the angle and segment order persisted in the backend.
  await page.reload()
  await expect(page.getByRole('heading', { level: 1, name: `Card Builder: ${show.name}` })).toBeVisible()
  await expect(page.getByText('2 segments booked')).toBeVisible()
  await expect(page.locator('span:text-is("#1")').locator('..').getByText('backstage', { exact: true })).toBeVisible()
  await expect(page.locator('span:text-is("#2")').locator('..').getByText('match', { exact: true })).toBeVisible()

  // Advance past the show date and verify the simulated show reflects both segments.
  await advanceWorld(request, seeded.account.token, seeded.world.id, 3)
  await page.goto(`/show/${show.id}`)
  await expect(page.getByRole('heading', { level: 1, name: show.name })).toBeVisible()
  await expect(page.getByText(/Rating: .+ \| Attendance: /)).toBeVisible()
  await expect(page.getByText('BACKSTAGE', { exact: true })).toBeVisible()
  await expect(page.getByText('MATCH', { exact: true })).toBeVisible()
  await expect(page.getByText('Awaiting simulation...')).toHaveCount(0)
})
