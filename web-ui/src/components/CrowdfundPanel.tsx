import { useEffect, useState } from 'react';
import { api, type Crowdfund } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const select = 'min-w-40 flex-1 rounded border border-gray-700 bg-surface p-1.5 text-sm text-white';
const money = (n: number) => `$${n.toLocaleString('en-US')}`;
const AIMS = [['modest', 'Modest'], ['fair', 'Fair'], ['bold', 'Bold']] as const;
type Pair = [string, string];

/** Promise fans a dream card and let them pay for it up front. */
export default function CrowdfundPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [data, setData] = useState<Crowdfund | null>(null);
  const [pairs, setPairs] = useState<Pair[]>([['', '']]);
  const [quote, setQuote] = useState<Record<string, number> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getCrowdfund(federationId, controller.signal)
      .then(d => { if (!controller.signal.aborted && d && 'now' in d) setData(d); })
      .catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!data) return null;
  const { now, roster } = data;
  const running = now?.status === 'open' || now?.status === 'owed';
  if (!running && !roster && !now) return null;
  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const set = (n: number, side: 0 | 1, id: string) => {
    setQuote(null);
    setPairs(pairs.map((p, i) => (i === n ? (side ? [p[0], id] : [id, p[1]]) : p)));
  };
  const used = new Set(pairs.flat());
  const ready = pairs.every(p => p[0] && p[1]);

  return (
    <section aria-labelledby="crowdfund" className="space-y-3 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="crowdfund" className="font-medium text-white">Crowdfunded card</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {now && (
        <div className="space-y-1">
          {running && <ul className="list-disc pl-5">{now.matches.map(m => <li key={m}>{m}</li>)}</ul>}
          {now.status === 'open' && (
            <>
              <progress className="h-2 w-full accent-amber-500" value={Math.min(now.raised, now.target)} max={now.target} aria-label="Raised so far" />
              <p>{money(now.raised)} of {money(now.target)} from {now.backers.toLocaleString('en-US')} fans. Closes {now.until}.</p>
            </>
          )}
          {now.status === 'owed' && <p>Fans paid {money(now.raised)}. Run every match on one show by {now.by} or give it back.</p>}
          {now.waiting && <p className="text-xs text-amber-300">Someone on the card is hurt, so {now.status === 'open' ? 'nobody is pledging' : 'the deadline is waiting'}.</p>}
          {!running && now.how && <p className="text-xs text-gray-400">Last time: {now.how}</p>}
        </div>
      )}
      {!running && data.next && <p className="text-xs text-gray-400">You can ask fans again from {data.next}.</p>}

      {!running && roster && roster.length > 1 && (
        <div className="space-y-2">
          <p className="text-xs text-gray-400">
            Promise up to {data.most} matches. Fans pledge for {data.days} days. Reach the target and you keep it all, but you owe them the card within {data.deliver_days} days.
          </p>
          {pairs.map((pair, n) => (
            <div key={n} className="flex flex-wrap items-center gap-2">
              {([0, 1] as const).map(side => (
                <select key={side} className={select} aria-label={`Match ${n + 1}, ${side ? 'second' : 'first'} wrestler`} value={pair[side]} onChange={e => set(n, side, e.target.value)}>
                  <option value="">Pick a wrestler</option>
                  {roster.filter(w => w.id === pair[side] || !used.has(w.id)).map(w => <option key={w.id} value={w.id}>{w.name} ({w.popularity})</option>)}
                </select>
              ))}
              {pairs.length > 1 && (
                <button type="button" className={button} aria-label={`Take out match ${n + 1}`} onClick={() => { setQuote(null); setPairs(pairs.filter((_, i) => i !== n)); }}>Take out</button>
              )}
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            {pairs.length < data.most && <button type="button" className={button} onClick={() => { setQuote(null); setPairs([...pairs, ['', '']]); }}>Add a match</button>}
            {!quote && (
              <button type="button" className={button} disabled={busy || !ready}
                onClick={() => void act(async () => setQuote(await api.quoteCrowdfund(federationId, pairs)))}>See targets</button>
            )}
            {quote && AIMS.map(([aim, label]) => (
              <button key={aim} type="button" className={button} disabled={busy}
                onClick={() => void act(async () => { setData(await api.startCrowdfund(federationId, pairs, aim)); setQuote(null); setPairs([['', '']]); })}>
                {label}: {money(quote[aim])}
              </button>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
