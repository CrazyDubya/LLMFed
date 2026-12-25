import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type EraEstate, type EraRunView, type EraRuns } from '../api/client';
import { useGame } from '../context/GameContext';
import { getErrorMessage } from '../utils/errors';
import { showYear } from '../utils/years';
import EraEstateForm from './EraEstateForm';
import EraHistory from './EraHistory';

const button = 'rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const field = 'max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';
const LENGTHS = [10, 25, 100, 500, 1000, 10_000, 100_000, 1_000_000];
const n = (value: number) => value.toLocaleString('en-US');

/** The life you grew up in, and the note you were left. */
function WhoYouAre({ estate, year }: { estate: EraEstate; year: number }) {
  const { life, note } = estate;
  return (
    <section className="bg-panel rounded-lg p-4 border border-amber-700 space-y-3 text-sm text-gray-200" aria-labelledby="you-heading">
      <h3 id="you-heading" className="font-semibold text-amber-300">You are {life.name}</h3>
      <p>Born in {showYear(life.born)}, {year - life.born} years old, in charge since {showYear(estate.since)}.{estate.regent ? ` ${estate.regent.name} runs things until ${showYear(estate.regent.until)}.` : ''}</p>
      {note && (
        <blockquote className="border-l-2 border-amber-600 pl-3" aria-label="The private note you were left">
          <p>{note.text}</p>
          <footer className="text-xs text-gray-400">{note.by}, {showYear(note.year)}. Only you can read this. {note.why}</footer>
        </blockquote>
      )}
      {estate.terms.length > 0 && <p>The will still asks: {estate.terms.map(t => t.say).join(' ')}</p>}
      {!!life.events?.length && (
        <details>
          <summary className="cursor-pointer text-gray-100">How you grew up</summary>
          <ul className="mt-1 list-disc pl-4 text-xs text-gray-300">{life.events.map(e => <li key={`${e.year}-${e.what}`}>{showYear(e.year)}, age {e.age}: {e.what}</li>)}</ul>
          {!!life.people?.length && <p className="mt-1 text-xs text-gray-300">{life.people.map(p => `${p.name}, ${p.is}`).join('. ')}.</p>}
          {!!life.memories?.some(m => m.wrong) && (
            <ul className="mt-1 list-disc pl-4 text-xs text-gray-400" aria-label="What you remember wrongly">
              {life.memories.filter(m => m.wrong).map(m => <li key={`${m.year}-${m.about}`}>{m.about} {m.wrong}</li>)}
            </ul>
          )}
        </details>
      )}
    </section>
  );
}

function Stops({ all, value, onChange }: { all: Record<string, string>; value: string[]; onChange: (next: string[]) => void }) {
  return (
    <fieldset className="space-y-1">
      <legend className="text-xs text-gray-400">Stop and wait for us</legend>
      {Object.entries(all).map(([key, label]) => (
        <label key={key} className="flex items-center gap-2 text-sm text-gray-200">
          <input type="checkbox" checked={value.includes(key)} onChange={() => onChange(value.includes(key) ? value.filter(v => v !== key) : [...value, key])} />
          {label}
        </label>
      ))}
    </fieldset>
  );
}

function Length({ value, onChange }: { value: number; onChange: (years: number) => void }) {
  return (
    <label className="block text-xs text-gray-400">
      Seasons to play
      <select className={`${field} mt-1 block`} value={value} onChange={e => onChange(Number(e.target.value))}>
        {LENGTHS.map(y => <option key={y} value={y}>{n(y)}</option>)}
      </select>
    </label>
  );
}

/** Long runs from this world: tens to a million seasons, lived through by heirs, and a way back in at any kept moment. */
export default function EraPanel({ worldId }: { worldId: string }) {
  const { setGame } = useGame();
  const navigate = useNavigate();
  const [data, setData] = useState<EraRuns | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [run, setRun] = useState<EraRunView | null>(null);
  const [years, setYears] = useState(100);
  const [stops, setStops] = useState<string[]>(['handover']);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [moment, setMoment] = useState('');
  const [sure, setSure] = useState(false);
  const [back, setBack] = useState<Awaited<ReturnType<typeof api.returnFromEra>> | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getEraRuns(worldId, controller.signal)
      .then(res => { if (!controller.signal.aborted && res) { setData(res); setOpen(now => now ?? res.runs[0]?.id ?? null); } })
      .catch(e => { if (!controller.signal.aborted) setError(getErrorMessage(e)); });
    return () => controller.abort();
  }, [worldId]);

  const read = useCallback(async (signal?: AbortSignal) => {
    if (!open) return;
    try {
      const seen = await api.getEraRun(worldId, open, signal);
      if (!signal?.aborted) setRun(seen);
    } catch (e) {
      if (!signal?.aborted) setError(getErrorMessage(e));
    }
  }, [worldId, open]);

  useEffect(() => {
    const controller = new AbortController();
    void read(controller.signal);
    return () => controller.abort();
  }, [read]);

  const running = run?.status === 'running';
  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(() => void read(), 3000);
    return () => clearInterval(timer);
  }, [running, read]);

  if (!data) return error ? <p role="alert" className="text-sm text-red-400">{error}</p> : <p className="text-sm text-gray-500">Opening the long view…</p>;

  const act = async (fn: () => Promise<unknown>) => {
    if (busy) return;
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
  const change = (fn: () => Promise<EraRunView>) => act(async () => setRun(await fn()));
  const begin = () => act(async () => {
    const made = await api.createEraRun(worldId, { years, stop_on: stops });
    setData({ ...data, runs: [made, ...data.runs] });
    setRun(made);
    setOpen(made.id);
  });
  const enter = (id: string) => act(async () => {
    const player = await api.getMyPlayer(id);
    setGame(id, player, [worldId]);
    navigate(player.player_type === 'promoter' ? '/promoter' : '/wrestler');
  });
  const go = (more?: number) => act(async () => {
    await api.goEraRun(worldId, run!.id, { ...(more ? { years: more } : {}), stop_on: stops });
    await read();
  });
  const remove = () => act(async () => {
    await api.removeEraRun(worldId, run!.id);
    const left = data.runs.filter(r => r.id !== run!.id);
    setData({ ...data, runs: left });
    setSure(false);
    setRun(null);
    setOpen(left[0]?.id ?? null);
  });

  return (
    <div className="space-y-4" data-testid="eras">
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      {data.estate && data.came_from && <WhoYouAre estate={data.estate} year={data.from_year} />}

      <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="eras-heading">
        <h3 id="eras-heading" className="text-sm font-semibold text-amber-300">The long view</h3>
        <p className="text-sm text-gray-300">
          Take a copy of this world and let it play on for as long as you like. Franchises pass to heirs, rules change, houses fall and return.
          This world stays exactly as it is, and you can come back into the other one at the end.
        </p>
        {data.runs.length > 1 && (
          <label className="block text-xs text-gray-400">
            Long run
            <select className={`${field} mt-1 block`} value={open ?? ''} onChange={e => { setRun(null); setBack(null); setOpen(e.target.value); }}>
              {data.runs.map(r => <option key={r.id} value={r.id}>{r.name}, from {showYear(r.began)}</option>)}
            </select>
          </label>
        )}
        {data.host ? (
          <details open={data.runs.length === 0}>
            <summary className="cursor-pointer text-sm text-gray-100">Start a new long run from {showYear(data.from_year)}</summary>
            <div className="mt-2 space-y-3">
              <Length value={years} onChange={setYears} />
              <Stops all={data.stops} value={stops} onChange={setStops} />
              <button type="button" className={button} disabled={busy} onClick={begin}>Copy this world</button>
              <p className="text-xs text-gray-400">Nothing plays yet. Everyone can write their will first.</p>
            </div>
          </details>
        ) : <p className="text-xs text-gray-400">The host starts and stops long runs. You can write your will and read everything here.</p>}
        {data.worlds.length > 0 && (
          <div className="border-t border-gray-800 pt-3">
            <h4 className="text-sm text-gray-100">Worlds that came out of it</h4>
            <ul className="mt-2 space-y-2">
              {data.worlds.map(w => (
                <li key={w.id} className="flex items-center justify-between gap-3 text-sm text-gray-200">
                  <span className="min-w-0 break-words">{w.name}</span>
                  <button type="button" className={`${button} shrink-0`} disabled={busy} aria-label={`Open ${w.name}`} onClick={() => enter(w.id)}>Open</button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      {run && (
        <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3 text-sm text-gray-200" aria-labelledby="run-heading">
          <h3 id="run-heading" className="font-semibold text-amber-300">{run.name}</h3>
          <p>
            {running ? `Playing. It's ${showYear(run.year)}, on the way to ${showYear(run.until)}.`
              : run.year === run.began ? `Ready to start in ${showYear(run.began)}.` : `It's ${showYear(run.year)}, in ${run.era.name}.`}
            {run.note ? ` ${run.note}` : ''}
          </p>
          {running && <progress className="h-2 w-full" value={run.year - run.began} max={run.until - run.began} aria-label="The long run" />}
          {data.host && (
            <div className="flex flex-wrap items-end gap-3">
              {running ? (
                <button type="button" className={button} disabled={busy || run.stopping} onClick={() => act(async () => { await api.stopEraRun(worldId, run.id); await read(); })}>
                  {run.stopping ? 'Stopping…' : 'Stop here'}
                </button>
              ) : (
                <>
                  {run.year < run.until
                    ? <button type="button" className={button} disabled={busy} onClick={() => go()}>{run.year === run.began ? 'Start' : `Carry on to ${showYear(run.until)}`}</button>
                    : <><Length value={years} onChange={setYears} /><button type="button" className={button} disabled={busy} onClick={() => go(years)}>Play on</button></>}
                  <button type="button" className={button} disabled={busy} onClick={sure ? remove : () => setSure(true)}>
                    {sure ? 'Remove it and its history for good' : 'Remove this run'}
                  </button>
                </>
              )}
            </div>
          )}
          {data.host && !running && (
            <div className="space-y-2 border-t border-gray-800 pt-3">
              <h4 className="text-gray-100">Come back</h4>
              <p className="text-xs text-gray-400">Makes a new full world from this moment, with everyone in charge of the house they left, as whoever runs it now.</p>
              <div className="flex flex-wrap items-end gap-3">
                <label className="block text-xs text-gray-400">
                  When
                  <select className={`${field} mt-1 block`} value={moment || (run.moments.find(m => m.now)?.id ?? '')} onChange={e => setMoment(e.target.value)}>
                    {run.moments.map(m => <option key={m.id} value={m.id}>{showYear(m.year)}, {m.label.toLowerCase() === 'now' ? 'now' : m.label}</option>)}
                  </select>
                </label>
                <button type="button" className={button} disabled={busy}
                  onClick={() => act(async () => {
                    const id = moment || run.moments.find(m => m.now)!.id;
                    const made = await api.returnFromEra(worldId, run.id, id, `${run.name}, ${showYear(run.moments.find(m => m.id === id)!.year)}`.slice(0, 100));
                    setBack(made);
                    setData({ ...data, worlds: [{ id: made.world_id, name: made.name }, ...data.worlds] });
                  })}>Make that world</button>
              </div>
              {back && (
                <div role="status" className="space-y-1">
                  <p>{back.name} is ready, and it's listed above with an Open button.</p>
                  {back.agents.map(a => <p key={a.name} className="text-xs text-gray-300">{a.name} needs this new key for {a.federation}, shown once: <code>{a.token}</code></p>)}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {run?.mine && !running && (
        <EraEstateForm key={`${run.id}-${run.year}-${run.mine.owner.name}-${run.mine.heirs.map(h => h.name).join()}`} mine={run.mine} busy={busy}
          onSave={body => change(() => api.saveEraEstate(worldId, run.id, body))} onHeir={(heir, sheet) => change(() => api.saveEraHeir(worldId, run.id, heir, sheet))} />
      )}
      {run && <EraHistory key={run.id} worldId={worldId} run={run} />}
    </div>
  );
}
