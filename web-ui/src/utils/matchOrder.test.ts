import { describe, expect, it } from 'vitest';
import { eliminationLine, entryLine, type MatchOrder } from './matchOrder';

describe('match order lines', () => {
  it('reads War Games entries with the advantage', () => {
    const order: MatchOrder = {
      kind: 'war_games', advantage: 1,
      entries: [
        { id: 'a', name: 'Ace', team: 0, minute: 0 }, { id: 'b', name: 'Blaze', team: 1, minute: 0 },
        { id: 'c', name: 'Cruz', team: 1, minute: 3 }, { id: 'd', name: 'Dex', team: 0, minute: 6 },
      ],
    };
    expect(entryLine(order)).toBe(
      'Blaze & Cruz won the advantage. In order: Ace (started), Blaze (started), Cruz (3 min), Dex (6 min).');
    expect(eliminationLine(order)).toBeNull();
  });

  it('reads Chamber pods and eliminations', () => {
    const order: MatchOrder = {
      kind: 'elimination_chamber',
      entries: [{ id: 'a', name: 'Ace', minute: 0, pod: null }, { id: 'b', name: 'Blaze', minute: 4, pod: 1 }],
      eliminations: [{ id: 'a', name: 'Ace', by_id: 'b', by_name: 'Blaze', minute: 9, how: 'pinfall' }],
    };
    expect(entryLine(order)).toBe('In order: Ace (started), Blaze (pod 1, 4 min).');
    expect(eliminationLine(order)).toBe('Ace by Blaze (9 min).');
    expect(entryLine(null)).toBeNull();
  });

  it('reads a gauntlet run', () => {
    const order: MatchOrder = {
      kind: 'gauntlet',
      entries: [{ id: 'r', name: 'Runner', minute: 0 }, { id: 'a', name: 'Ace', minute: 0 },
        { id: 'b', name: 'Blaze', minute: 7 }],
      eliminations: [{ id: 'a', name: 'Ace', by_id: 'r', by_name: 'Runner', minute: 7, how: 'pinfall' },
        { id: 'r', name: 'Runner', by_id: 'b', by_name: 'Blaze', minute: 13, how: 'submission' }],
    };
    expect(entryLine(order)).toBe('Runner took them on in order: Ace (0 min), Blaze (7 min).');
    expect(eliminationLine(order)).toBe('Ace by Runner (7 min), Runner by Blaze (13 min).');
  });
});
