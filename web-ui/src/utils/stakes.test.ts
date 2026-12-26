import { expect, it } from 'vitest';
import { stakesFor } from './stakes';

it('offers what the match can carry', () => {
  expect(stakesFor('singles', 2, true)).toContain('career');
  expect(stakesFor('singles', 2, true)).not.toContain('team_split');
  expect(stakesFor('tag_team', 4, false)).toEqual(['team_split', 'stable_disbands']);
  expect(stakesFor('tag_team', 3, false)).toEqual([]);
  expect(stakesFor('war_games', 8, false)).toEqual(['stable_disbands']);
  expect(stakesFor('triple_threat', 3, false)).toEqual([]);
});
