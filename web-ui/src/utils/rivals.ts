import type { Invasion, RivalsView } from '../api/client';

export function isRivalsView(data: unknown): data is RivalsView {
  const v = data as RivalsView;
  return !!data && typeof data === 'object' && Array.isArray(v.rivals) && Array.isArray(v.talks)
    && Array.isArray(v.invasions) && Array.isArray(v.roster);
}

export const APPROACH_LABELS: Record<string, string> = {
  respect: 'Show respect',
  trash_talk: 'Talk trash',
  truce: 'Offer a truce',
  apologize: 'Apologise',
  challenge: 'Dare them to invade',
};

export const RESPONSE_LABELS: Record<string, string> = {
  brawl: 'Meet them head on',
  security: 'Call security',
  ignore: 'Let it play out',
};

/** "Your Ace, Blaze crash Saturday Slam on 2026-04-05" */
export function invasionLine(inv: Invasion): string {
  const names = inv.wrestlers.map(w => w.name).join(', ') || 'Their people';
  const who = inv.direction === 'out' ? `Your ${names}` : `${inv.invader.name}'s ${names}`;
  const where = inv.direction === 'out' ? `${inv.target.name}'s ${inv.show.name}` : `your ${inv.show.name}`;
  if (inv.status === 'planned') return `${who} will crash ${where} on ${inv.show.game_date}`;
  if (inv.status === 'called_off') return `Called off: ${who} at ${where}`;
  const won = inv.direction === 'out' ? inv.succeeded : !inv.succeeded;
  return `${who} crashed ${where}: ${won ? 'it went your way' : 'it went their way'}`;
}
