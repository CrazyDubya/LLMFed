import { expect, test as base, type Page } from '@playwright/test'
import type { RegisteredAccount, SeededPlayer } from './api'

export interface BrowserSession {
  token: string
  worldId?: string | null
  player?: SeededPlayer | null
}

type StorageLike = {
  clear(): void
  setItem(key: string, value: string): void
}

/**
 * Seeds auth and active-game localStorage keys before the page loads any route,
 * allowing specs to jump directly to target screens without UI login/setup loops.
 */
export async function authenticatePage(page: Page, session: BrowserSession): Promise<void> {
  await page.addInitScript((payload: BrowserSession) => {
    const storage = (globalThis as { localStorage?: StorageLike }).localStorage
    if (!storage) return
    storage.clear()
    storage.setItem('token', payload.token)
    if (payload.worldId) storage.setItem('worldId', payload.worldId)
    if (payload.player) {
      storage.setItem('playerId', payload.player.id)
      storage.setItem('playerType', payload.player.player_type)
      if (payload.player.federation_id) storage.setItem('federationId', payload.player.federation_id)
      if (payload.player.wrestler_id) storage.setItem('wrestlerId', payload.player.wrestler_id)
    }
  }, session)
}

export async function authenticateSpectator(page: Page, account: RegisteredAccount): Promise<void> {
  await authenticatePage(page, { token: account.token })
}

export const test = base.extend<{ pageErrors: Error[] }>({
  pageErrors: [
    async ({ page }, provide) => {
      const errors: Error[] = []
      const onPageError = (err: Error) => errors.push(err)
      page.on('pageerror', onPageError)
      await provide(errors)
      page.off('pageerror', onPageError)
      expect(errors, `Unhandled browser page errors: ${errors.map(e => e.message).join('; ')}`).toEqual([])
    },
    { auto: true },
  ],
})

export { expect }
