import type { DreamMatch, DreamSource } from '../api/client';

/** Every place a wrestler can be picked from: each world now, then its checkpoints. */
export function sourceOptions(sources: DreamSource[]): { value: string; label: string; group: string }[] {
  const out: { value: string; label: string; group: string }[] = [];
  for (const world of sources) {
    const group = world.this_world ? `${world.name} (this world)` : world.name;
    out.push({ value: world.source, label: `${world.name} now (${world.game_date})`, group });
    for (const cp of world.checkpoints) {
      out.push({ value: cp.source, label: `Checkpoint: ${cp.name} (${cp.game_date})`, group });
    }
  }
  return out;
}

/** "Ace vs. Brick", or "Ace & Cole vs. Brick & Dex" for teams. */
export function matchupLine(match: Pick<DreamMatch, 'entrants'>): string {
  const teams = new Map<string, string[]>();
  for (const e of match.entrants) {
    const key = e.team == null ? e.key : `team-${e.team}`;
    teams.set(key, [...(teams.get(key) ?? []), e.name]);
  }
  return [...teams.values()].map(names => names.join(' & ')).join(' vs. ');
}

/** The spot log read through entrant names instead of keys. */
export function spotLine(match: DreamMatch, spot: NonNullable<DreamMatch['spots']>[number]): string {
  if (spot.description) return spot.description;
  const name = (key: string) => match.entrants.find(e => e.key === key)?.name ?? key;
  return `${name(spot.attacker)} hits ${spot.move} on ${name(spot.defender)}`;
}

export function stars(rating: number | null): string {
  if (rating == null) return '';
  return `${rating.toFixed(1)}★`;
}
