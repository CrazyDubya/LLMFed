import { useEffect, useState, type FormEvent } from 'react';
import { api, type Sandbox } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const field = 'w-20 rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200';
const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const words = (name: string) => name.replace(/_/g, ' ');

type Act = (fn: () => Promise<Sandbox>) => Promise<void>;
/** The numbers in a form that somebody filled in. */
const filled = (e: FormEvent<HTMLFormElement>) => Object.fromEntries(
  [...new FormData(e.currentTarget)].filter(([, v]) => String(v) !== '').map(([k, v]) => [k, String(v)]));

function PromotionForm({ worldId, promotion, busy, act }: { worldId: string; promotion: Sandbox['promotions'][number]; busy: boolean; act: Act }) {
  return (
    <form key={`${promotion.id}-${promotion.budget}-${promotion.prestige}`} className="flex flex-wrap items-center gap-2 text-xs text-gray-400" onSubmit={e => {
      e.preventDefault();
      const got = filled(e);
      void act(() => api.sandboxPromotion(worldId, promotion.id, { budget: Number(got.budget), prestige: Number(got.prestige) }));
    }}>
      <label>Money $ <input name="budget" type="number" required defaultValue={promotion.budget} step="any" className={`${field} w-32`} /></label>
      <label>Prestige <input name="prestige" type="number" required min={0} max={100} defaultValue={promotion.prestige ?? 0} className={field} /></label>
      <button type="submit" className={button} disabled={busy}>Set it</button>
    </form>
  );
}

function WrestlerForm({ worldId, wrestler, stats, busy, act }: {
  worldId: string; wrestler: Sandbox['wrestlers'][number]; stats: string[]; busy: boolean; act: Act;
}) {
  return (
    <form className="space-y-2 text-xs text-gray-400" onSubmit={e => {
      e.preventDefault();
      const got = filled(e);
      const number = (k: string) => got[k] === undefined ? undefined : Number(got[k]);
      void act(() => api.sandboxWrestler(worldId, wrestler.id, {
        popularity: number('popularity'), morale: number('morale'), condition: number('condition'),
        stats: Object.fromEntries(stats.filter(s => got[s] !== undefined).map(s => [s, Number(got[s])])),
        injured_weeks: number('injured_weeks'),
        contract_ends: got.contract_ends && got.contract_ends !== wrestler.contract_ends ? got.contract_ends : undefined,
      }));
    }}>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        {(['popularity', 'morale', 'condition'] as const).map(k => (
          <label key={k} className="flex items-center justify-between gap-2 capitalize">{k}
            <input name={k} type="number" min={0} max={100} defaultValue={wrestler[k] ?? ''} className={field} /></label>
        ))}
        {stats.map(k => (
          <label key={k} className="flex items-center justify-between gap-2 capitalize">{words(k)}
            <input name={k} type="number" min={1} max={100} defaultValue={wrestler.stats[k] ?? ''} className={field} /></label>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <label>{wrestler.injured ? 'Out hurt. Weeks from today (0 heals them)' : 'Put out hurt for weeks'}{' '}
          <input name="injured_weeks" type="number" min={0} max={52} className={field} /></label>
        {wrestler.contract_ends && <label>Contract ends <input name="contract_ends" type="date" defaultValue={wrestler.contract_ends} className={`${field} w-36`} /></label>}
        <button type="submit" className={button} disabled={busy}>Change {wrestler.name}</button>
      </div>
    </form>
  );
}

/** Change a solo world by hand. Once it's on, the world is a sandbox for good and earns no trophies. */
export default function SandboxPanel({ worldId, dayKey }: { worldId: string; dayKey?: string | null }) {
  const [data, setData] = useState<Sandbox | null>(null);
  const [asking, setAsking] = useState(false);
  const [who, setWho] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getSandbox(worldId, controller.signal)
      .then(found => { if (!controller.signal.aborted && Array.isArray(found?.wrestlers)) setData(found); })
      .catch(() => { /* not yours to change */ });
    return () => controller.abort();
  }, [worldId, dayKey]);

  if (!data || (!data.since && data.why_not)) return null;
  const act: Act = async fn => {
    setBusy(true);
    setError('');
    try {
      setData(await fn());
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const [kind, id] = who.split(':');
  const promotion = kind === 'p' ? data.promotions.find(p => p.id === id) : undefined;
  const wrestler = kind === 'w' ? data.wrestlers.find(w => w.id === id) : undefined;

  return (
    <section aria-labelledby="sandbox" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="sandbox" className="font-medium text-white">Sandbox</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {!data.since ? (asking ? (
        <div className="space-y-2 text-xs">
          <p>This can't be undone. From today this world shows no achievements and gives out no season trophies.</p>
          <div className="flex gap-2">
            <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.sandboxOn(worldId))}>Make it a sandbox</button>
            <button type="button" className={button} onClick={() => setAsking(false)}>Keep it as it is</button>
          </div>
        </div>
      ) : (
        <div className="space-y-2 text-xs text-gray-400">
          <p>Change money, skills, injuries and contracts by hand. A world you do that in earns no trophies.</p>
          <button type="button" className={button} onClick={() => setAsking(true)}>Turn on the sandbox</button>
        </div>
      )) : (
        <>
          <p className="text-xs text-gray-400">A sandbox since {data.since}. No achievements or season trophies here.</p>
          <select aria-label="What to change" value={who} onChange={e => setWho(e.target.value)}
            className="w-full rounded border border-gray-700 bg-surface p-2 text-sm text-gray-200">
            <option value="">Pick a promotion or a wrestler</option>
            <optgroup label="Promotions">{data.promotions.map(p => <option key={p.id} value={`p:${p.id}`}>{p.name}</option>)}</optgroup>
            <optgroup label="Wrestlers">{data.wrestlers.map(w => <option key={w.id} value={`w:${w.id}`}>{w.name}</option>)}</optgroup>
          </select>
          {promotion && <PromotionForm key={promotion.id} worldId={worldId} promotion={promotion} busy={busy} act={act} />}
          {wrestler && <WrestlerForm key={wrestler.id} worldId={worldId} wrestler={wrestler} stats={data.stats} busy={busy} act={act} />}
        </>
      )}
    </section>
  );
}
