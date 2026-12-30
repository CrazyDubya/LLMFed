import { api } from '../api/client';

const asking = new Map<string, Promise<Map<string, any>>>();

/**
 * One match of a show. Matches asked for in the same moment share one request
 * for the whole show; any it doesn't bring is asked for by itself.
 */
export async function loadMatch(showId: string, matchId: string, signal?: AbortSignal): Promise<any> {
  let show = asking.get(showId);
  if (!show) {
    show = api.getShowResults(showId).then(
      matches => new Map((Array.isArray(matches) ? matches : []).map(match => [match.id, match])),
      () => new Map(),
    );
    asking.set(showId, show);
    void Promise.resolve().then(() => asking.delete(showId)); // the next moment asks again, so it's never old
  }
  return (await show).get(matchId) ?? api.getMatch(matchId, signal);
}
