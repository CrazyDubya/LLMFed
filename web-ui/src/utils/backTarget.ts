import type { PlayerType } from '../api/client';

/**
 * Where a page's Back link goes. A fixed parent, not the browser history,
 * so Back still works after a refresh or from a shared link.
 */
export function backTarget(
  playerType: PlayerType | null | undefined,
  watchWorldId?: string | null,
): { to: string; label: string } {
  if (watchWorldId) return { to: `/watch/${encodeURIComponent(watchWorldId)}`, label: 'Back to Watch' };
  if (playerType === 'promoter') return { to: '/promoter/shows', label: 'Back to your shows' };
  if (playerType === 'wrestler') return { to: '/wrestler', label: 'Back to your dashboard' };
  if (playerType === 'manager') return { to: '/manager', label: 'Back to your clients' };
  return { to: '/setup', label: 'Back to your worlds' };
}
