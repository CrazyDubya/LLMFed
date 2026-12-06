import type {
  FederationVision,
  PlannedStorylineInput,
  PlannedStorylineType,
} from '../api/client';

export const MAX_CHALLENGERS = 3;

export const STORYLINE_TYPE_LABELS: Record<PlannedStorylineType, string> = {
  feud: 'Feud',
  championship_chase: 'Title chase',
  betrayal: 'Betrayal',
  alliance: 'Alliance',
};

export type Person = { id: string; name: string };

/** Everyone on the roster, placed or not, by name. */
export function rosterPeople(plan: FederationVision): Person[] {
  const people: Person[] = [
    ...plan.tiers.flatMap(t => t.wrestlers.map(w => ({ id: w.id, name: w.name }))),
    ...plan.unplaced.map(p => ({ id: p.id, name: p.name ?? 'Unknown' })),
  ];
  return people.sort((a, b) => a.name.localeCompare(b.name));
}

/**
 * The plan's storylines as the server takes them back. Wrestlers who have left are dropped,
 * an entry left with fewer than two is dropped, and a PPV that has already happened is cleared.
 */
export function storylinesForSave(plan: FederationVision, rosterIds: Set<string>): PlannedStorylineInput[] {
  const out: PlannedStorylineInput[] = [];
  for (const s of plan.planned_storylines) {
    const ids = s.wrestlers.map(w => w.id).filter(id => rosterIds.has(id));
    if (ids.length < 2) continue;
    out.push({
      wrestler_ids: ids,
      ...(s.type ? { type: s.type } : {}),
      ...(s.status ? { status: s.status } : {}),
      ...(s.notes ? { notes: s.notes } : {}),
      target_ppv_id: s.target_ppv_name ? s.target_ppv_id : null,
    });
  }
  return out;
}
