import { seedPromoterWorld } from './fixtures/api'
import { authenticatePage, expect, test } from './fixtures/test'

test('completed show renders on Shows Hub, Show Viewer, and shareable Show Page', async ({ page, request }) => {
  const start = Date.now()
  const seeded = await seedPromoterWorld(request, {
    prefix: 'live',
    rosterSize: 4,
    withChampionship: true,
    withStoryline: true,
    withShow: 'completed',
  })
  expect(Date.now() - start, 'API seeding should finish quickly').toBeLessThan(5_000)

  const show = seeded.show!

  await authenticatePage(page, {
    token: seeded.account.token,
    worldId: seeded.world.id,
    player: seeded.player,
  })

  // Shows Hub lists the completed show.
  await page.goto('/shows')
  await expect(page.getByRole('heading', { level: 1, name: 'Shows Hub' })).toBeVisible()
  await expect(page.getByText(show.name)).toBeVisible()

  // Show Viewer (/show/:showId) renders rating, attendance, title match, and segments.
  await page.goto(`/show/${show.id}`)
  await expect(page.getByRole('heading', { level: 1, name: show.name })).toBeVisible()
  await expect(page.getByText(/Rating: .+ \| Attendance: /)).toBeVisible()
  await expect(page.getByText('TITLE MATCH', { exact: true })).toBeVisible()
  await expect(page.getByText('Awaiting simulation...')).toHaveCount(0)

  // Navigate to the shareable Show Page (/show/:showId/page).
  await page.getByRole('link', { name: 'Poster and share page' }).click()
  await expect(page).toHaveURL(new RegExp(`/show/${show.id}/page$`))
  await expect(page.getByRole('heading', { level: 1, name: show.name })).toBeVisible()
  await expect(page.locator('svg').first()).toBeVisible()
  await expect(page.getByText(/stars · .+ fans/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Download poster' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Full show with replays' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})
