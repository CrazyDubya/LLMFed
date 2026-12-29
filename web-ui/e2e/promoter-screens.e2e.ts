import { seedPromoterWorld } from './fixtures/api'
import { authenticatePage, expect, test } from './fixtures/test'

const UNVISITED_PROMOTER_SCREENS = [
  'locker-room',
  'creative',
  'talent-offers',
  'titles',
  'storylines',
  'factions',
  'relationships',
  'news',
  'business',
  'assistant',
  'create',
] as const

test('promoter dashboard loads /play, /tournaments, and all promoter screens without errors', async ({ page, request }) => {
  const start = Date.now()
  const seeded = await seedPromoterWorld(request, {
    prefix: 'screens',
    rosterSize: 4,
    withChampionship: true,
    withStoryline: true,
    withShow: 'upcoming',
  })
  expect(Date.now() - start, 'API seeding should finish quickly').toBeLessThan(5_000)

  await authenticatePage(page, {
    token: seeded.account.token,
    worldId: seeded.world.id,
    player: seeded.player,
  })

  // /play resolves to PromoterDashboard for promoter players.
  await page.goto('/play')
  await expect(page.getByRole('heading', { level: 1, name: seeded.federationName })).toBeVisible()

  // Visit each previously unvisited promoter screen.
  for (const slug of UNVISITED_PROMOTER_SCREENS) {
    await page.goto(`/promoter/${slug}`)
    await expect(page.getByRole('heading', { level: 1, name: seeded.federationName })).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
  }

  // Verify seeded title and storyline appear on their respective screens.
  await page.goto('/promoter/titles')
  await expect(page.getByRole('heading', { level: 3, name: seeded.championship!.name, exact: true })).toBeVisible()

  await page.goto('/promoter/storylines')
  await expect(page.getByRole('heading', { level: 3, name: seeded.storyline!.name, exact: true })).toBeVisible()

  // /tournaments renders the tournaments hub cleanly.
  await page.goto('/tournaments')
  await expect(page.getByRole('heading', { level: 1, name: 'Tournaments' })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Your tournaments' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})
