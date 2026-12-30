import { seedPromoterWorld } from './fixtures/api'
import { authenticatePage, expect, test } from './fixtures/test'

test('story and record pages render live world history, titles, feuds, and wrestler profiles', async ({ page, request }) => {
  const start = Date.now()
  const seeded = await seedPromoterWorld(request, {
    prefix: 'story',
    rosterSize: 4,
    withChampionship: true,
    withStoryline: true,
    withShow: 'completed',
  })
  expect(Date.now() - start, 'API seeding should finish quickly').toBeLessThan(5_000)

  const champion = seeded.roster[0]
  const challenger = seeded.roster[1]
  const championship = seeded.championship!
  const storyline = seeded.storyline!
  const show = seeded.show!

  await authenticatePage(page, {
    token: seeded.account.token,
    worldId: seeded.world.id,
    player: seeded.player,
  })

  // /records — Record Book
  await page.goto('/records')
  await expect(page.getByRole('heading', { level: 1, name: 'Record book' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Best-rated matches' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Most wins' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)

  // /shows — Shows Hub
  await page.goto('/shows')
  await expect(page.getByRole('heading', { level: 1, name: 'Shows Hub' })).toBeVisible()
  await expect(page.getByText(show.name)).toBeVisible()
  // /scheduler/status requires admin role, so non-admin players see the Auto-Ticker alert in the sidebar.
  await expect(page.getByRole('alert').filter({ hasNotText: /auto-ticker status/i })).toHaveCount(0)

  // /wrestlers/:wrestlerId — Wrestler Profile Page
  await page.goto(`/wrestlers/${champion.id}`)
  await expect(page.getByRole('heading', { level: 1, name: champion.name })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Record' })).toBeVisible()
  await expect(page.getByText('No matches yet.')).toHaveCount(0)
  await expect(page.getByRole('link', { name: storyline.name })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)

  // /titles/:championshipId — Championship Lineage Page
  await page.goto(`/titles/${championship.id}`)
  await expect(page.getByRole('heading', { level: 1, name: championship.name })).toBeVisible()
  await expect(page.getByText(/Champion:/)).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)

  // /feuds/:storylineId — Feud Story Page
  await page.goto(`/feuds/${storyline.id}`)
  await expect(page.getByRole('heading', { level: 1, name: storyline.name })).toBeVisible()
  await expect(page.getByRole('link', { name: champion.name }).first()).toBeVisible()
  await expect(page.getByRole('link', { name: challenger.name }).first()).toBeVisible()
  await expect(page.getByTestId('feud-record')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})
