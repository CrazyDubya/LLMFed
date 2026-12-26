import { seedSpectatorWorld } from './fixtures/api'
import { authenticateSpectator, expect, test } from './fixtures/test'

test('spectator watches a shared world archive, news, and completed show results', async ({ page, request }) => {
  const start = Date.now()
  const seeded = await seedSpectatorWorld(request, { prefix: 'spec' })
  expect(Date.now() - start, 'API seeding should finish quickly').toBeLessThan(5_000)

  await authenticateSpectator(page, seeded.spectator)

  await page.goto(`/watch/${seeded.host.world.id}`)
  await expect(page.getByText('Watching', { exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { level: 1, name: seeded.host.world.name })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Show archive' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'News' })).toBeVisible()

  // Both completed and upcoming shows appear in the spectator archive.
  const completedSection = page.getByRole('region', { name: 'Completed results' })
  await expect(completedSection.getByRole('link', { name: seeded.completedShow.name })).toBeVisible()

  const upcomingSection = page.getByRole('region', { name: 'Upcoming booked cards' })
  await expect(upcomingSection.getByRole('link', { name: seeded.upcomingShow.name })).toBeVisible()

  await expect(page.getByRole('alert')).toHaveCount(0)

  // Opening a show from Watch Mode preserves watch navigation back to /watch/:worldId.
  await completedSection.getByRole('link', { name: seeded.completedShow.name }).click()
  await expect(page).toHaveURL(new RegExp(`/show/${seeded.completedShow.id}\\?watch=`))
  await expect(page.getByRole('heading', { level: 1, name: seeded.completedShow.name })).toBeVisible()
  await expect(page.getByText(/Rating: .+ \| Attendance: /)).toBeVisible()

  await page.getByRole('link', { name: 'Back to Watch' }).click()
  await expect(page).toHaveURL(new RegExp(`/watch/${seeded.host.world.id}$`))
})
