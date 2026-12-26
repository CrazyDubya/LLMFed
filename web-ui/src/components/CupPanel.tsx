import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type CupEntrant, type CupView } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const EACH = 2;
const who = (e: CupEntrant | null) => e ? `${e.name} (${e.federation})` : 'To be decided';

/** The Cup: your entries in August, the brackets in September, and everyone who has won it. */
export default function CupPanel({ federationId }: { federationId: string }) {
  const [cup, setCup] = useState<CupView | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getCup(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.past)) setCup(data); })
      .catch(() => { /* the page works without it */ });
    return () => controller.abort();
  }, [federationId]);

  if (!cup || (!cup.stage && cup.past.length === 0)) return null;

  const pick = async (gender: 'male' | 'female', chosen: string[], slot: number, id: string) => {
    const next = [...chosen];
    next[slot] = id;
    setBusy(true);
    setError('');
    try {
      setCup(await api.enterCup(federationId, gender, next.filter(Boolean)));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="cup-heading" className="rounded-xl border border-amber-800 bg-panel p-5 space-y-4">
      <div>
        <h2 id="cup-heading" className="heading-display text-xl font-semibold">The Cup{cup.year ? ` ${cup.year}` : ''}</h2>
        <p className="mt-1 text-sm text-gray-400">
          Once a year every promotion sends two men and two women. {cup.host && cup.stage !== 'over' && `${cup.host} hosts this one.`}
        </p>
      </div>
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}

      {cup.entries && (
        <div className="space-y-3">
          <p className="text-sm text-gray-300">Who do you send? You can change your mind until the draw on August 31.</p>
          {cup.entries.map(e => (
            <div key={e.key} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="w-16 capitalize text-gray-400">{e.key}</span>
              {e.roster.length === 0 ? <span className="text-gray-500">Nobody healthy to send.</span>
                : Array.from({ length: Math.min(EACH, e.roster.length) }, (_, slot) => (
                  <select key={slot} aria-label={`${e.key} entrant ${slot + 1}`} disabled={busy} value={e.chosen[slot] ?? ''}
                    onChange={ev => void pick(e.gender, e.chosen, slot, ev.target.value)}
                    className="rounded border border-gray-700 bg-surface px-2 py-1 text-white">
                    {e.roster.filter(w => w.wrestler_id === e.chosen[slot] || !e.chosen.includes(w.wrestler_id))
                      .map(w => <option key={w.wrestler_id} value={w.wrestler_id}>{w.name}</option>)}
                  </select>
                ))}
            </div>
          ))}
        </div>
      )}

      {cup.nights.length > 0 && (
        <p className="text-sm text-gray-400">
          {cup.nights.map((n, i) => (
            <span key={n.show_id}>{i > 0 && ', '}<Link className="text-amber-300 underline-offset-4 hover:underline" to={`/show/${n.show_id}/page`}>
              Night {i + 1}</Link> on {n.date}</span>
          ))}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {cup.brackets.map(b => (
          <div key={b.key}>
            <h3 className="font-semibold text-white">{b.name}{b.winner && <span className="text-amber-300">: {who(b.winner)} won it</span>}</h3>
            {b.rounds.map((r, i) => (
              <div key={r.round} className="mt-2">
                <h4 className="text-xs uppercase text-gray-500">{i === b.rounds.length - 1 ? 'Final' : `Round ${r.round}`}</h4>
                <ul className="text-sm text-gray-300">
                  {r.bouts.filter(m => m.a || m.b || i > 0).map((m, j) => (
                    <li key={j}>
                      {i === 0 && (!m.a || !m.b) ? `${who(m.a ?? m.b)} goes straight through` : `${who(m.a)} vs ${who(m.b)}`}
                      {m.winner && m.a && m.b && <span className="text-green-400"> · {m.winner}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        ))}
      </div>
      {cup.past.length > 0 && (
        <details className="text-sm text-gray-300">
          <summary className="cursor-pointer text-gray-400">Past winners</summary>
          <ul className="mt-2 space-y-1">
            {cup.past.map(p => (
              <li key={p.year}>
                {p.year}, hosted by {p.host}: {Object.values(p.winners).map(w => `${w.name} (${w.federation})`).join(' and ') || 'no winner'}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
