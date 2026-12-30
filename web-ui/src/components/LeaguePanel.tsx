import { SectionHeading } from './ui';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type LeagueRules, type LeagueView } from '../api/client';
import { formatDollars } from '../utils/currency';
import { useRealtimeOptional } from '../context/RealtimeContext';
import { getErrorMessage } from '../utils/errors';
import { hostDealLine, rulesLines } from '../utils/league';
import { Button } from './ui';

const panelClass = 'bg-inset border border-gray-800 rounded-lg p-4';

interface LeaguePanelProps {
  worldId: string;
  dayKey?: string;
}

type Draft = { cap: string; min: string; max: string; deadline: string; veto: boolean; sealed: boolean; rookies: boolean; on: boolean };

function draftOf(rules: LeagueRules): Draft {
  return {
    cap: rules.salary_cap != null ? String(Math.round(rules.salary_cap)) : '',
    min: String(rules.roster_min),
    max: String(rules.roster_max),
    deadline: rules.deadline ?? '',
    veto: rules.host_veto,
    sealed: rules.sealed_bids ?? true,
    rookies: rules.rookie_draft ?? true,
    on: rules.on,
  };
}

/** League rules in a shared world: the cap, roster limits, the trade deadline, the host veto and the deals log. */
export default function LeaguePanel({ worldId, dayKey }: LeaguePanelProps) {
  const realtime = useRealtimeOptional();
  const leagueNonce = realtime?.leagueNonceByWorld[worldId] ?? 0;
  const [league, setLeague] = useState<LeagueView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [editing, setEditing] = useState<Draft | null>(null);
  const inFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getLeague(worldId, controller.signal)
      .then(view => { setLeague(view); setError(null); })
      .catch(err => { if (!controller.signal.aborted) setError(getErrorMessage(err)); });
    return () => controller.abort();
  }, [worldId, dayKey, leagueNonce]);

  const run = useCallback(async (key: string, action: () => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(key);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }, []);

  if (!league?.shared) {
    return error ? <p role="alert" className="text-xs text-red-400">{error}</p> : null;
  }

  const save = () => run('save', async () => {
    if (!editing) return;
    const view = await api.setLeagueRules(worldId, {
      on: editing.on,
      salary_cap: editing.cap.trim() ? Number(editing.cap) : null,
      roster_min: Number(editing.min),
      roster_max: Number(editing.max),
      deadline: editing.deadline.trim() || null,
      host_veto: editing.veto,
      sealed_bids: editing.sealed,
      rookie_draft: editing.rookies,
    });
    setLeague(view);
    setEditing(null);
  });
  const decide = (dealId: string, approve: boolean) => run(`${approve ? 'ok' : 'veto'}-${dealId}`, async () => {
    await api.hostDecideDeal(dealId, approve);
    setLeague(await api.getLeague(worldId));
  });

  return (
    <section aria-label="League rules" className={panelClass} data-testid="league-panel">
      <div className="flex items-center justify-between mb-2">
        <SectionHeading as="h2" variant="panel" className="text-sm font-semibold text-gray-300">League rules</SectionHeading>
        {league.is_host && !editing && (
          <Button size="sm" variant="secondary" onClick={() => setEditing(draftOf(league.rules))}>Change</Button>
        )}
      </div>
      {error && <p role="alert" className="mb-2 text-xs text-red-400">{error}</p>}

      {editing ? (
        <div className="space-y-2 text-xs text-gray-300">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={editing.on} onChange={e => setEditing({ ...editing, on: e.target.checked })} />
            Rules on
          </label>
          <label className="block">Weekly salary cap (blank for none)
            <input aria-label="Salary cap" inputMode="numeric" className="ml-2 w-28 rounded bg-gray-900 px-1"
              value={editing.cap} onChange={e => setEditing({ ...editing, cap: e.target.value })} />
          </label>
          <label className="block">Fewest wrestlers
            <input aria-label="Fewest wrestlers" inputMode="numeric" className="ml-2 w-14 rounded bg-gray-900 px-1"
              value={editing.min} onChange={e => setEditing({ ...editing, min: e.target.value })} />
          </label>
          <label className="block">Most wrestlers
            <input aria-label="Most wrestlers" inputMode="numeric" className="ml-2 w-14 rounded bg-gray-900 px-1"
              value={editing.max} onChange={e => setEditing({ ...editing, max: e.target.value })} />
          </label>
          <label className="block">Trade deadline, month-day (blank for none)
            <input aria-label="Trade deadline" placeholder="11-01" className="ml-2 w-16 rounded bg-gray-900 px-1"
              value={editing.deadline} onChange={e => setEditing({ ...editing, deadline: e.target.value })} />
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={editing.veto} onChange={e => setEditing({ ...editing, veto: e.target.checked })} />
            I can veto trades and loans between other promoters
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={editing.sealed} onChange={e => setEditing({ ...editing, sealed: e.target.checked })} />
            Stars out of contract go to a sealed-bid night
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={editing.rookies} onChange={e => setEditing({ ...editing, rookies: e.target.checked })} />
            A rookie draft each January
          </label>
          <div className="flex gap-2 pt-1">
            <Button size="sm" onClick={save} disabled={busy === 'save'}>Save rules</Button>
            <Button size="sm" variant="secondary" onClick={() => setEditing(null)}>Cancel</Button>
          </div>
        </div>
      ) : (
        <ul className="space-y-0.5 text-xs text-gray-300">
          {rulesLines(league.rules).map(line => <li key={line}>{line}</li>)}
          {league.rules.on && league.deadline_passed && <li className="text-amber-300">The trade deadline has passed.</li>}
        </ul>
      )}

      {league.rules.on && league.teams.length > 0 && (
        <ul className="mt-3 space-y-1 text-xs" aria-label="Promotions in the league">
          {league.teams.map(team => (
            <li key={team.federation_id} className="flex justify-between gap-2">
              <span className={team.yours ? 'text-white' : 'text-gray-400'}>{team.name}{team.yours ? ' (you)' : ''}</span>
              <span className="text-gray-400">
                {team.roster} wrestlers
                {team.payroll != null && `, ${formatDollars(team.payroll)} a week`}
                {team.cap_room != null && (team.cap_room >= 0
                  ? `, ${formatDollars(team.cap_room)} under the cap`
                  : `, ${formatDollars(-team.cap_room)} over the cap`)}
              </span>
            </li>
          ))}
        </ul>
      )}

      {league.awaiting_host.length > 0 && (
        <div className="mt-3">
          <SectionHeading as="h3" variant="panel" className="text-xs font-semibold text-gray-300">Waiting on you</SectionHeading>
          <p className="text-xs text-gray-500">Both promoters said yes. If you say nothing for three days, it goes through.</p>
          <ul className="mt-1 space-y-2">
            {league.awaiting_host.map(deal => (
              <li key={deal.id} className="rounded border border-gray-800 p-2 text-xs text-gray-300">
                <p>{deal.proposer} and {deal.partner}: {hostDealLine(deal)}</p>
                <div className="mt-1 flex gap-2">
                  <Button size="sm" onClick={() => decide(deal.id, true)} disabled={busy !== null}>Let it through</Button>
                  <Button size="sm" variant="secondary" onClick={() => decide(deal.id, false)} disabled={busy !== null}>
                    Veto
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {league.log.length > 0 && (
        <details className="mt-3 text-xs">
          <summary className="cursor-pointer text-gray-400">Signings and deals ({league.log.length})</summary>
          <ul className="mt-1 space-y-0.5 text-gray-400">
            {league.log.map((entry, i) => (
              <li key={`${entry.date}-${i}`}><span className="text-gray-500">{entry.date}</span> {entry.text}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
