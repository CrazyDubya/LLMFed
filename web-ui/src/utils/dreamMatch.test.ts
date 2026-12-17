import { describe, expect, it } from 'vitest';
import type { DreamEntrant, DreamMatch, DreamSource } from '../api/client';
import { matchupLine, sourceOptions, spotLine, stars } from './dreamMatch';

const entrant = (key: string, name: string, team: number | null = null): DreamEntrant => ({
  key, name, label: 'Main now', source: 'world:w1', world_id: 'w1', snapshot_id: null, wrestler_id: key,
  as_of: null, team,
});

describe('dream match helpers', () => {
  it('lists each world now, then its checkpoints', () => {
    const sources: DreamSource[] = [{
      world_id: 'w1', name: 'Main', game_date: '2026-03-01', this_world: true, source: 'world:w1',
      checkpoints: [{ source: 'snapshot:s1', snapshot_id: 's1', name: 'Draft', game_date: '2026-01-01' }],
    }];
    expect(sourceOptions(sources)).toEqual([
      { value: 'world:w1', label: 'Main now (2026-03-01)', group: 'Main (this world)' },
      { value: 'snapshot:s1', label: 'Checkpoint: Draft (2026-01-01)', group: 'Main (this world)' },
    ]);
  });

  it('joins tag partners', () => {
    expect(matchupLine({ entrants: [entrant('e1', 'Ace', 1), entrant('e2', 'Cole', 1),
      entrant('e3', 'Brick', 2), entrant('e4', 'Dex', 2)] })).toBe('Ace & Cole vs. Brick & Dex');
    expect(matchupLine({ entrants: [entrant('e1', 'Ace'), entrant('e2', 'Brick'), entrant('e3', 'Cole')] }))
      .toBe('Ace vs. Brick vs. Cole');
  });

  it('reads spots by name and shows stars', () => {
    const match = { entrants: [entrant('e1', 'Ace'), entrant('e2', 'Brick')] } as DreamMatch;
    const spot = { tick: 1, attacker: 'e1', defender: 'e2', move: 'Suplex', description: '', is_finish: false,
      is_near_fall: false, is_finisher: false };
    expect(spotLine(match, spot)).toBe('Ace hits Suplex on Brick');
    expect(spotLine(match, { ...spot, description: 'A big one' })).toBe('A big one');
    expect(stars(3.75)).toBe('3.8★');
    expect(stars(null)).toBe('');
  });
});
