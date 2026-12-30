import { useRef, useState, type FormEvent } from 'react';
import { flushSync } from 'react-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, useNavigate, useParams } from 'react-router';
import { api, type Tournament, type TournamentBout, type TournamentFormat } from '../api/client';
import CrownPanel from '../components/CrownPanel';
import CupPanel from '../components/CupPanel';
import { useGame } from '../context/GameContext';
import { useWorldSocket } from '../hooks/useWorldSocket';
import WrestlerLink from '../components/WrestlerLink';
import { getErrorMessage } from '../utils/errors';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

type Scope = { worldId: string; federationId: string };
const PAGE_SIZE = 20;
const LEAGUE_ENTRANT_LIMIT = 6;
const frame = 'mx-auto min-h-screen max-w-6xl space-y-6 px-5 py-8 text-gray-200';
const panel = 'rounded-xl border border-gray-800 bg-panel p-5';
const link = 'text-amber-300 underline-offset-4 hover:underline';
const input = 'rounded border border-gray-700 bg-surface px-3 py-2 text-gray-100';
const moveButton = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-amber-400 hover:text-amber-200 disabled:opacity-35 disabled:hover:border-gray-700 disabled:hover:text-gray-200';
const button = 'rounded bg-amber-500 px-3 py-2 text-sm font-semibold text-gray-950 hover:bg-amber-400 disabled:opacity-45';
const formats = { single_elimination: 'Single elimination', double_elimination: 'Double elimination', round_robin: 'Round robin' };
const statusLabels = { waiting: 'Awaiting entrants', ready: 'Ready to book', booked: 'Booked', completed: 'Completed',
  bye: 'Bye', skipped: 'Not needed' };
const outcomeLabels = { decisive: '', draw: 'Draw · book on a later show', forfeit: 'Forfeit',
  double_forfeit: 'Both entrants forfeited', did_not_run: 'Did not run · book on a later show' };
const detailKey = ({ worldId, federationId }: Scope, id: string) => ['tournament', worldId, federationId, id];
const listKey = ({ worldId, federationId }: Scope) => ['tournaments', worldId, federationId];

export default function TournamentsPage() {
  const { worldId, federationId } = useGame();
  const { tournamentId } = useParams();
  if (!worldId || !federationId) return <Navigate to="/setup" replace />;
  const scope = { worldId, federationId };
  const key = `${worldId}/${federationId}/${tournamentId ?? ''}`;
  return tournamentId ? <Bracket key={key} scope={scope} id={tournamentId} /> : <TournamentHub key={key} scope={scope} />;
}

function TournamentHub({ scope }: { scope: Scope }) {
  useDocumentTitle('Tournaments');
  const { worldId, federationId } = scope;
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [offset, setOffset] = useState(0);
  const [name, setName] = useState('');
  const [format, setFormat] = useState<TournamentFormat>('single_elimination');
  const [entrants, setEntrants] = useState<string[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const locked = useRef(false);
  const league = format === 'round_robin';
  const atLeagueLimit = league && entrants.length >= LEAGUE_ENTRANT_LIMIT;
  const canCreate = !!name.trim() && entrants.length >= 2 && (!league || entrants.length <= LEAGUE_ENTRANT_LIMIT);
  const moveButtons = useRef(new Map<string, HTMLButtonElement | null>());
  const tournaments = useQuery({
    queryKey: [...listKey(scope), offset], queryFn: () => api.listTournaments(worldId, federationId, offset),
  });
  const roster = useQuery({
    queryKey: ['tournament-roster', worldId, federationId],
    queryFn: async (): Promise<{ id: string; name: string }[]> =>
      (await api.getRoster(federationId)).filter(w => w.is_active && w.world_id === worldId),
  });

  function move(index: number, offset: -1 | 1) {
    const target = index + offset;
    const next = [...entrants];
    [next[index], next[target]] = [next[target], next[index]];
    flushSync(() => setEntrants(next));
    const canKeepMoving = offset < 0 ? target > 0 : target < next.length - 1;
    const direction = (offset < 0) === canKeepMoving ? 'up' : 'down';
    moveButtons.current.get(`${next[target]}:${direction}`)?.focus();
  }

  async function create(event: FormEvent) {
    event.preventDefault();
    if (locked.current || !canCreate) return;
    locked.current = true;
    setPending(true);
    setError('');
    try {
      const tournament = await api.createTournament(worldId, federationId, {
        name: name.trim(), format, wrestler_ids: entrants,
      });
      queryClient.setQueryData(detailKey(scope, tournament.tournament_id), tournament);
      await queryClient.invalidateQueries({ queryKey: listKey(scope) });
      navigate(`/tournaments/${tournament.tournament_id}`);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      locked.current = false;
      setPending(false);
    }
  }

  return (
    <PageShell mainClassName={frame}>
      <Link to="/promoter" className={link}>← Promoter dashboard</Link>
      <h1 className="text-3xl font-bold text-amber-300">Tournaments</h1>
      <p className="text-gray-400">Seed your roster, book bouts on your shows, and follow the results round by round.</p>
      <CrownPanel worldId={worldId} federationId={federationId} />
      <CupPanel federationId={federationId} />
      <div className="grid gap-6 lg:grid-cols-2">
        <section className={panel} aria-label="Your tournaments">
          <h2 className="heading-display mb-4 text-xl font-semibold">Your tournaments</h2>
          {tournaments.isPending && <p role="status">Loading tournaments…</p>}
          {tournaments.isError && <p role="alert">Could not load tournaments. <button className={link} onClick={() => tournaments.refetch()}>Retry</button></p>}
          {tournaments.data?.length === 0 && <p className="text-gray-400">No tournaments on this page.</p>}
          <ul className="space-y-3">
            {tournaments.data?.map(cup => (
              <li key={cup.tournament_id} className="rounded-lg border border-gray-800 px-4 py-3">
                <Link className={link} to={`/tournaments/${cup.tournament_id}`}>{cup.name}</Link>
                <p className="text-sm text-gray-400">{formats[cup.format]} · {cup.participant_count} entrants · {cup.is_complete ? 'Complete' : 'In progress'}</p>
              </li>
            ))}
          </ul>
          <div className="mt-4 flex gap-4">
            {offset > 0 && <button className={link} onClick={() => setOffset(offset - PAGE_SIZE)}>Previous</button>}
            {tournaments.data?.length === PAGE_SIZE && <button className={link} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</button>}
          </div>
        </section>
        <form className={`${panel} space-y-4`} onSubmit={create}>
          <h2 className="heading-display text-xl font-semibold">Seed a tournament</h2>
          <label className="grid gap-1">Tournament name
            <input className={input} required maxLength={100} value={name} disabled={pending} onChange={e => setName(e.target.value)} />
          </label>
          <label className="grid gap-1">Bracket format
            <select className={input} value={format} disabled={pending} onChange={e => setFormat(e.target.value as TournamentFormat)}>
              {Object.entries(formats).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <fieldset disabled={pending} aria-describedby="tournament-seed-help">
            <legend>Roster entrants</legend>
            <p id="tournament-seed-help" className="mb-2 text-sm text-gray-400">
              {league
                ? `One league, up to ${LEAGUE_ENTRANT_LIMIT} entrants. Each pair meets once: 3 points for a win, 1 for a draw, 0 for a loss.`
                : 'Select at least two wrestlers, then move them up or down to set their seeds.'}
            </p>
            {league && entrants.length > LEAGUE_ENTRANT_LIMIT && (
              <p role="alert" className="mb-2 text-sm text-amber-300">Remove entrants to reach the six-wrestler limit.</p>
            )}
            {roster.isPending && <p role="status">Loading roster…</p>}
            {roster.isError && <p role="alert">Could not load the roster. <button type="button" className={link} onClick={() => roster.refetch()}>Retry</button></p>}
            {roster.data?.length === 0 && <p>No active wrestlers on this roster.</p>}
            <div className="max-h-56 space-y-1 overflow-auto">
              {roster.data?.map(w => {
                const seed = entrants.indexOf(w.id) + 1;
                return (
                  <label key={w.id} className="flex items-center gap-2 p-1">
                    <input type="checkbox" checked={seed > 0} disabled={!seed && atLeagueLimit} onChange={() => setEntrants(ids =>
                      ids.includes(w.id) ? ids.filter(id => id !== w.id) : [...ids, w.id])} />
                    {w.name} {seed > 0 && <span className="text-sm text-amber-300">Seed {seed}</span>}
                  </label>
                );
              })}
            </div>
            {entrants.length > 0 && <>
              <h3 id="tournament-seed-order" className="mt-4 mb-2 text-sm font-semibold text-gray-300">Seed order</h3>
              <ol aria-labelledby="tournament-seed-order" className="space-y-1">
                {entrants.map((id, index) => {
                  const wrestler = roster.data?.find(w => w.id === id);
                  const name = wrestler?.name ?? id;
                  return (
                    <li key={id} className="flex items-center gap-3 rounded-lg border border-gray-800 bg-inset px-3 py-2">
                      <span className="w-14 shrink-0 text-sm font-semibold text-amber-300">Seed {index + 1}</span>
                      <span className="grow truncate">{name}</span>
                      {(['up', 'down'] as const).map(direction => (
                        <button key={direction} type="button" className={moveButton}
                          ref={el => { moveButtons.current.set(`${id}:${direction}`, el); }}
                          disabled={direction === 'up' ? index === 0 : index === entrants.length - 1}
                          onClick={() => move(index, direction === 'up' ? -1 : 1)}>
                          Move {direction} <span className="sr-only">{name}</span>
                        </button>
                      ))}
                    </li>
                  );
                })}
              </ol>
            </>}
          </fieldset>
          {error && <p role="alert" className="text-red-300">{error}</p>}
          <button className={button} disabled={pending || !canCreate}>
            {pending ? 'Creating…' : 'Create tournament'}
          </button>
        </form>
      </div>
    </PageShell>
  );
}

function groupBouts(bouts: TournamentBout[]) {
  const groups = new Map<string, TournamentBout[]>();
  for (const bout of bouts) {
    const label = bout.stage === 'grand_final' ? 'Grand final'
      : bout.stage === 'reset_final' ? 'Reset final'
        : bout.stage === 'decider' ? 'First-place decider'
        : `${bout.stage === 'winners' ? 'Winners · ' : bout.stage === 'losers' ? 'Losers · ' : ''}Round ${bout.round_number}`;
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label)?.push(bout);
  }
  return [...groups];
}

function LeagueStandings({ rows }: { rows: NonNullable<Tournament['standings']> }) {
  return (
    <section className={panel}>
      <h2 id="league-standings" className="heading-display mb-2 text-lg font-semibold text-white">League standings</h2>
      <p className="mb-3 text-sm text-gray-400">Win 3 · Draw 1 · Loss 0. Head-to-head breaks two-way ties; unresolved first place goes to a decider.</p>
      <table aria-labelledby="league-standings" className="w-full text-sm">
        <thead className="text-gray-400">
          <tr>
            <th scope="col" className="py-2 text-left">Wrestler</th>
            <th scope="col" className="px-2 text-right"><abbr title="Wins">W</abbr></th>
            <th scope="col" className="px-2 text-right"><abbr title="Draws">D</abbr></th>
            <th scope="col" className="px-2 text-right"><abbr title="Losses">L</abbr></th>
            <th scope="col" className="px-2 text-right">Pts</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(row => (
            <tr key={row.wrestler_id} className="border-t border-gray-800">
              <th scope="row" className="py-2 text-left font-medium"><WrestlerLink id={row.wrestler_id} name={row.name} /></th>
              <td className="px-2 text-right">{row.wins}</td>
              <td className="px-2 text-right">{row.draws}</td>
              <td className="px-2 text-right">{row.losses}</td>
              <td className="px-2 text-right font-semibold text-amber-300">{row.points}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Bracket({ scope, id }: { scope: Scope; id: string }) {
  const { worldId, federationId } = scope;
  const queryClient = useQueryClient();
  const key = detailKey(scope, id);
  const detail = useQuery({ queryKey: key, queryFn: ({ signal }) => api.getTournament(worldId, federationId, id, signal), retry: false });
  const cup = detail.data;
  useDocumentTitle(cup?.name, 'Tournaments');
  const hasReady = !!cup?.bouts.some(b => b.status === 'ready');
  const shows = useQuery({
    queryKey: ['tournament-shows', worldId, federationId], enabled: hasReady,
    queryFn: async () => {
      const [cards, world] = await Promise.all([api.getShows(federationId, 50, 'booking'), api.getWorld(worldId)]);
      return cards.filter(show => !show.is_completed && !show.is_canceled && show.game_date >= world.current_game_date);
    },
  });
  const [selected, setSelected] = useState<Record<string, string>>({});
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState('');
  const locked = useRef(false);

  const refresh = () => {
    void detail.refetch();
    void queryClient.invalidateQueries({ queryKey: ['tournament-shows', worldId, federationId] });
  };
  useWorldSocket(cup && !cup.is_complete ? worldId : null, {
    onTick: refresh, onReconnect: refresh,
    onMessage: event => { if (event.type === 'connected') refresh(); },
  });

  async function book(boutId: string, showId: string) {
    if (locked.current || !showId) return;
    locked.current = true;
    setPending(boutId);
    setError('');
    try {
      const booked = await api.bookTournamentBout(worldId, federationId, id, boutId, showId);
      await queryClient.cancelQueries({ queryKey: key });
      queryClient.setQueryData<Tournament>(key, booked);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      locked.current = false;
      setPending(null);
    }
  }

  if (!cup) return <PageShell mainClassName={frame}>
    {detail.isPending ? <p role="status">Loading bracket…</p>
      : <p role="alert">Could not load this tournament. <Link to="/tournaments" className={link}>Back to tournaments</Link></p>}
  </PageShell>;

  const entrants = new Map(cup.participants.map(p => [p.wrestler_id, p]));
  const league = cup.format === 'round_robin';
  return (
    <PageShell mainClassName={frame}>
      <Link to="/tournaments" className={link}>← Tournaments</Link>
      <header className="rounded-xl border border-amber-900 bg-panel p-6">
        <p className="text-sm font-semibold uppercase tracking-wider text-amber-300">{formats[cup.format]} · {cup.participant_count} entrants</p>
        <h1 className="mt-2 text-3xl font-bold text-white">{cup.name}</h1>
        {cup.is_complete
          ? <p className="mt-3 text-lg font-semibold text-amber-300">{cup.winner_id ? `Champion: ${entrants.get(cup.winner_id)?.name}` : 'Complete · no champion'}</p>
          : <p className="mt-3 text-gray-300">Book ready bouts on an upcoming show. {league ? 'Results update the league standings.' : 'The bracket advances when each bout runs.'}</p>}
      </header>
      {error && <p role="alert" className="text-red-300">{error}</p>}
      {detail.isError && <p role="alert">Could not refresh the bracket. <button className={link} onClick={refresh}>Retry</button></p>}
      {hasReady && shows.isError && <p role="alert">Could not load upcoming shows. <button className={link} onClick={() => shows.refetch()}>Retry</button></p>}
      {cup.standings && <LeagueStandings rows={cup.standings} />}
      <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
        {groupBouts(cup.bouts).map(([label, bouts]) => (
          <section className={panel} key={label} aria-label={label}>
            <h2 className="heading-display mb-3 text-lg font-semibold text-white">{label}</h2>
            <ul className="space-y-3">
              {bouts.map(bout => {
                const upcoming = shows.data?.filter(show => !bout.show_date || show.game_date > bout.show_date);
                const showId = upcoming?.find(show => show.id === selected[bout.match_id])?.id ?? '';
                const status = !bout.active && bout.status === 'waiting' ? 'If needed'
                  : bout.status === 'completed' && !bout.show_id ? 'Bye' : statusLabels[bout.status];
                const outcome = league && bout.status === 'completed' && bout.last_outcome === 'draw'
                  ? 'Draw · 1 point each' : bout.last_outcome && outcomeLabels[bout.last_outcome];
                return (
                  <li key={bout.match_id} className="space-y-2 rounded-lg border border-gray-800 bg-inset p-3">
                    <div className="flex justify-between text-xs text-gray-400"><span>Bout {bout.match_number}</span><span>{status}</span></div>
                    {(bout.entrant_ids ?? [bout.participant_a_id, bout.participant_b_id]).map((entrant, slot) => {
                      const wrestler = entrant ? entrants.get(entrant) : undefined;
                      return <p key={slot} className={entrant && bout.winner_id === entrant ? 'font-semibold text-amber-300' : 'text-gray-200'}>
                        {wrestler ? `#${wrestler.seed} · ${wrestler.name}` : '—'}
                        {entrant && bout.winner_id === entrant && <span className="ml-2 text-xs uppercase">{league ? 'Winner' : 'Advances'}</span>}
                      </p>;
                    })}
                    {bout.show_id && <Link className={`${link} block text-sm`} to={`/show/${bout.show_id}${bout.status === 'booked' ? '/book' : ''}`}>{bout.show_name}</Link>}
                    {outcome && <p className="text-sm text-amber-300">{outcome}</p>}
                    {bout.status === 'ready' && !cup.is_complete && (
                      upcoming?.length ? <div className="flex flex-wrap items-end gap-2">
                        <label className="grid grow gap-1 text-xs text-gray-300">Show for bout {bout.match_number}
                          <select className={input} value={showId} disabled={pending !== null} onChange={e =>
                            setSelected(previous => ({ ...previous, [bout.match_id]: e.target.value }))}>
                            <option value="">Select a show</option>
                            {upcoming.map(show => <option key={show.id} value={show.id}>{show.name} · {show.game_date}</option>)}
                          </select>
                        </label>
                        <button type="button" className={button} disabled={!showId || pending !== null} onClick={() => book(bout.match_id, showId)}>
                          {pending === bout.match_id ? 'Booking…' : 'Book bout'}
                        </button>
                      </div> : <p className="text-sm text-gray-400">{shows.isPending ? 'Loading shows…' : upcoming?.length === 0 ? 'No eligible upcoming shows.' : ''}</p>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </div>
    </PageShell>
  );
}
