/**
 * Where a page's Back link goes. A fixed parent, not the browser history,
 * so Back still works after a refresh or from a shared link.
 */
export function backTarget(playerType: 'promoter' | 'wrestler' | null | undefined): { to: string; label: string } {
  if (playerType === 'promoter') return { to: '/promoter/shows', label: 'Back to your shows' };
  if (playerType === 'wrestler') return { to: '/wrestler', label: 'Back to your dashboard' };
  return { to: '/setup', label: 'Back to your worlds' };
}
