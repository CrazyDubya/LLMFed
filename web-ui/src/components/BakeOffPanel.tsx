import { useEffect, useState } from 'react';
import { api, type BakeOff } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const POLL_MS = 3000;

const money = (n: number) => `${n < 0 ? '-' : '+'}$${Math.abs(n).toLocaleString('en-US')}`;
const signed = (n: number) => `${n > 0 ? '+' : ''}${n}`;

/** AI bookers play the same quarter with your promotion, each in a private copy, and the scoreboard that follows. */
export default function BakeOffPanel({ federationId }: { federationId: string }) {
  const [view, setView] = useState<BakeOff | null>(null);
  const [out, setOut] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const running = view?.job?.status === 'running';

  useEffect(() => {
    const controller = new AbortController();
    const load = () => api.getBakeOff(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.bookers)) setView(data); })
      .catch(() => { /* the business tab still works without it */ });
    void load();
    const timer = running ? setInterval(() => void load(), POLL_MS) : undefined;
    return () => { controller.abort(); clearInterval(timer); };
  }, [federationId, running]);

  if (!view) return null;
  const { job, result } = view;
  const chosen = view.bookers.map(b => b.key).filter(k => !out.includes(k));

  const act = async (fn: () => Promise<BakeOff>) => {
    setBusy(true);
    setError('');
    try {
      setView(await fn());
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3" aria-labelledby="bake-off-heading">
      <div>
        <h3 id="bake-off-heading" className="text-sm font-semibold text-amber-300">Booker bake-off</h3>
        <p className="text-xs text-gray-400">
          Hand your promotion to AI bookers for {view.weeks} weeks, each in a private copy that starts from today with the
          same luck. Nothing in your world changes, and it uses no AI budget.
        </p>
      </div>

      {running && job ? (
        <div className="space-y-1 text-xs text-gray-300">
          <progress className="w-full" value={job.days_done} max={job.days_total} aria-label="Bake-off progress" />
          <p className="flex items-center justify-between gap-2">
            <span>{job.now ? `${job.now} has the book.` : 'Getting ready.'} Day {job.days_done} of {job.days_total}.</span>
            <button type="button" className="underline text-gray-400" disabled={busy}
              onClick={() => void act(() => api.stopBakeOff(federationId))}>Stop</button>
          </p>
        </div>
      ) : (
        <fieldset className="space-y-2">
          <legend className="text-xs text-gray-400">Who gets a go?</legend>
          {view.bookers.map(b => (
            <label key={b.key} className="flex items-start gap-2 text-sm text-gray-200">
              <input type="checkbox" className="mt-1" checked={!out.includes(b.key)} disabled={busy}
                onChange={e => setOut(o => e.target.checked ? o.filter(k => k !== b.key) : [...o, b.key])} />
              <span>{b.label} <span className="text-xs text-gray-500">{b.blurb}</span></span>
            </label>
          ))}
          <button type="button" disabled={busy || chosen.length < 2}
            className="rounded bg-amber-600 px-3 py-1 text-sm text-white disabled:bg-gray-700"
            onClick={() => void act(() => api.startBakeOff(federationId, chosen))}>
            Start the bake-off
          </button>
          {job?.status === 'failed' && <p role="alert" className="text-xs text-red-400">The last one broke down partway. Nothing in your world was touched.</p>}
          {job?.status === 'stopped' && <p className="text-xs text-gray-500">The last one was stopped before it finished.</p>}
        </fieldset>
      )}

      {result && result.rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-gray-300">
            <caption className="text-left text-gray-400 pb-1">
              {result.rows[0].label} came out on top over {result.weeks} weeks from {result.started_on}.
            </caption>
            <thead className="text-gray-500">
              <tr>
                <th className="text-left">Booker</th><th className="text-right">Average show</th><th className="text-right">Fans</th>
                <th className="text-right">Money</th><th className="text-right">Prestige</th><th className="text-right">Roster popularity</th>
              </tr>
            </thead>
            <tbody>
              {result.rows.map(r => {
                const best = (key: string) => `text-right ${r.best_at.includes(key) ? 'text-green-400' : ''}`;
                return (
                  <tr key={r.booker} data-testid="bake-off-row">
                    <td>
                      {r.label}
                      {r.best_match && <span className="block text-gray-500">Best: {r.best_match.who} ({r.best_match.stars.toFixed(2)}★)</span>}
                    </td>
                    <td className={best('rating')}>{r.rating.toFixed(2)}★</td>
                    <td className={best('fans')}>{r.fans.toLocaleString('en-US')}</td>
                    <td className={best('money')}>{money(r.money)}</td>
                    <td className={best('prestige')}>{signed(r.prestige)}</td>
                    <td className={best('popularity')}>{signed(r.popularity)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
