export interface MatchParticipant {
  wrestler_id: string;
  name: string;
  role: string;
  team: number | null;
}

/** Group competitors into sides: one entry per solo wrestler, or shared team numbers grouped together. */
export function groupMatchupSides(participants: MatchParticipant[]): MatchParticipant[][] {
  const sides = new Map<string, MatchParticipant[]>();
  for (const p of participants) {
    if (p.role !== 'competitor') continue;
    const key = p.team === null ? `solo:${p.wrestler_id}` : `team:${p.team}`;
    sides.set(key, [...(sides.get(key) ?? []), p]);
  }
  return [...sides.values()];
}

/** "A vs B" for singles, "A & B vs C & D" when participants carry team numbers. */
export function formatMatchup(participants: MatchParticipant[]): string {
  return groupMatchupSides(participants).map(side => side.map(p => p.name).join(' & ')).join(' vs ');
}
