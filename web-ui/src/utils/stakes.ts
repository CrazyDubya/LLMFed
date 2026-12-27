import type { MatchStakes } from '../api/client';

/** What can be put on the line in this match (game_service.stakes_service checks the teams and stables). */
export function stakesFor(matchType: string, wrestlers: number, oneOnOne: boolean): MatchStakes[] {
  if (oneOnOne) return ['loser_leaves_town', 'career', 'hair', 'stable_disbands'];
  if (matchType === 'tag_team' && wrestlers === 4) return ['team_split', 'stable_disbands'];
  if (matchType === 'war_games' && wrestlers >= 6) return ['stable_disbands'];
  return [];
}
