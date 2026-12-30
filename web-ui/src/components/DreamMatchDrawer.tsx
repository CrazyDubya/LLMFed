import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type DreamFormat, type DreamMatch, type DreamMatchesView, type DreamPick, type DreamRoster } from '../api/client';
import DreamCard from './DreamCard';
import { matchupLine, sourceOptions, spotLine, stars } from '../utils/dreamMatch';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface DreamMatchDrawerProps {
  worldId: string;
  onClose: () => void;
}

type Slot = { source: string; wrestlerId: string };

/** Book an exhibition between wrestlers from any of your worlds or checkpoints. Never canon. */
export default function DreamMatchDrawer({ worldId, onClose }: DreamMatchDrawerProps) {
  const [view, setView] = useState<DreamMatchesView | null>(null);
  const [format, setFormat] = useState<DreamFormat>('singles');
  const [slots, setSlots] = useState<Slot[]>([]);
  const [rosters, setRosters] = useState<Record<string, DreamRoster>>({});
  const [result, setResult] = useState<DreamMatch | null>(null);
  const [card, setCard] = useState<{ line: string; pick: DreamPick }[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const requested = useRef(new Set<string>());

  useEffect(() => {
    headingRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    const controller = new AbortController();
    api.getDreamMatches(worldId, controller.signal)
      .then(v => {
        setView(v);
        const first = v.sources[0]?.source ?? '';
        setSlots([{ source: first, wrestlerId: '' }, { source: first, wrestlerId: '' }]);
      })
      .catch(err => { if (!controller.signal.aborted) setError(getErrorMessage(err)); });
    return () => controller.abort();
  }, [worldId]);

  const loadRoster = useCallback((source: string) => {
    if (!source || requested.current.has(source)) return;
    requested.current.add(source);
    api.getDreamRoster(worldId, source)
      .then(r => setRosters(prev => ({ ...prev, [source]: r })))
      .catch(err => { requested.current.delete(source); setError(getErrorMessage(err)); });
  }, [worldId]);

  useEffect(() => { slots.forEach(s => loadRoster(s.source)); }, [slots, loadRoster]);

  const pickFormat = (key: DreamFormat) => {
    const size = view?.formats.find(f => f.key === key)?.size ?? 2;
    const fallback = slots[0]?.source ?? view?.sources[0]?.source ?? '';
    setFormat(key);
    setSlots(Array.from({ length: size }, (_, i) => slots[i] ?? { source: fallback, wrestlerId: '' }));
    setResult(null);
  };

  const setSlot = (i: number, slot: Slot) => {
    setSlots(slots.map((s, j) => (j === i ? slot : s)));
    setResult(null);
  };

  const teamGame = format === 'tag_team';
  const ready = slots.length > 0 && slots.every(s => s.source && s.wrestlerId);
  const run = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      const match = await api.runDreamMatch(worldId, format,
        slots.map(s => ({ source: s.source, wrestler_id: s.wrestlerId })));
      setResult(match);
      setView(v => (v ? { ...v, history: [{ ...match, spots: undefined }, ...v.history] } : v));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const addToCard = () => {
    const names = slots.map(s => rosters[s.source]?.wrestlers.find(w => w.id === s.wrestlerId)?.name ?? '?');
    const line = teamGame ? `${names[0]} & ${names[1]} vs ${names[2]} & ${names[3]}` : names.join(' vs ');
    setCard(c => [...c, { line, pick: { match_type: format, entrants: slots.map(s => ({ source: s.source, wrestler_id: s.wrestlerId })) } }]);
    setSlots(slots.map(s => ({ ...s, wrestlerId: '' })));
    setResult(null);
  };

  const openPast = async (id: string) => {
    setError(null);
    try {
      setResult(await api.getDreamMatch(worldId, id));
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const options = view ? sourceOptions(view.sources) : [];
  const groups = [...new Set(options.map(o => o.group))];

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <button type="button" aria-label="Close dream match" tabIndex={-1} onClick={onClose}
        className="absolute inset-0 bg-black/50 cursor-default" />
      <div role="dialog" aria-modal="true" aria-labelledby="dream-match-title"
        className="relative w-full max-w-lg h-full overflow-y-auto bg-inset border-l border-gray-800 p-4 space-y-4">
        <div className="flex items-center justify-between">
          <SectionHeading as="h2" variant="panel" id="dream-match-title" ref={headingRef} tabIndex={-1}
            className="text-sm font-semibold text-gray-200 focus:outline-none">
            Dream match
          </SectionHeading>
          <button type="button" onClick={onClose} className="text-xs text-gray-400 hover:text-gray-200">Close</button>
        </div>
        <p className="text-xs text-gray-500">
          Pick wrestlers from any of your worlds, now or at a checkpoint. It's an exhibition: nothing in any world
          changes, and everyone comes in fresh.
        </p>
        {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
        {!view && !error && <p className="text-xs text-gray-500">Loading your worlds...</p>}

        {view && (
          <div className="space-y-3">
            <label className="block text-xs text-gray-400">Match
              <select aria-label="Match" value={format} onChange={e => pickFormat(e.target.value as DreamFormat)}
                className="mt-1 w-full bg-surface border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200">
                {view.formats.map(f => <option key={f.key} value={f.key}>{f.label}</option>)}
              </select>
            </label>

            {slots.map((slot, i) => {
              const roster = rosters[slot.source];
              return (
                <fieldset key={i} className="rounded border border-gray-800 p-2 space-y-1">
                  <legend className="px-1 text-xs text-gray-400">
                    {teamGame ? `Team ${i < 2 ? 1 : 2}, wrestler ${(i % 2) + 1}` : `Wrestler ${i + 1}`}
                  </legend>
                  <select aria-label={`From, wrestler ${i + 1}`} value={slot.source}
                    onChange={e => setSlot(i, { source: e.target.value, wrestlerId: '' })}
                    className="w-full bg-surface border border-gray-700 rounded px-2 py-1 text-xs text-gray-200">
                    {groups.map(g => (
                      <optgroup key={g} label={g}>
                        {options.filter(o => o.group === g).map(o => (
                          <option key={o.value} value={o.value}>{o.label}</option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                  <select aria-label={`Wrestler ${i + 1}`} value={slot.wrestlerId} disabled={!roster}
                    onChange={e => setSlot(i, { ...slot, wrestlerId: e.target.value })}
                    className="w-full bg-surface border border-gray-700 rounded px-2 py-1 text-xs text-gray-200">
                    <option value="">{roster ? 'Pick a wrestler' : 'Loading...'}</option>
                    {roster?.wrestlers.map(w => (
                      <option key={w.id} value={w.id}>{w.name}{w.is_active ? '' : ' (retired)'}</option>
                    ))}
                  </select>
                </fieldset>
              );
            })}

            <button type="button" onClick={run} disabled={!ready || busy}
              className="w-full px-3 py-2 rounded bg-amber-700 hover:bg-amber-600 text-sm text-white disabled:opacity-50">
              {busy ? 'Ringing the bell...' : 'Ring the bell'}
            </button>
            <button type="button" onClick={addToCard} disabled={!ready || busy || card.length >= 8}
              className="w-full px-3 py-2 rounded border border-gray-700 text-sm text-gray-200 hover:border-gray-500 disabled:opacity-50">
              Put it on a supercard
            </button>
            <DreamCard worldId={worldId} card={card} onChange={setCard} onOpen={id => void openPast(id)} />
          </div>
        )}

        {result && (
          <section aria-label="Dream match result" className="rounded border border-amber-800/60 p-3 space-y-2">
            <p className="text-sm text-gray-200">{matchupLine(result)}</p>
            <p className="text-sm font-semibold text-amber-300">
              {result.result} {stars(result.match_rating)}
            </p>
            {result.finish_description && <p className="text-xs text-gray-400">{result.finish_description}</p>}
            <ul className="text-xs text-gray-500 space-y-0.5">
              {result.entrants.map(e => <li key={e.key}>{e.name}: {e.label}</li>)}
            </ul>
            {result.spots && result.spots.length > 0 && (
              <details className="text-xs">
                <summary className="cursor-pointer text-gray-400">Move by move ({result.spots.length})</summary>
                <ol className="mt-1 space-y-0.5 text-gray-400">
                  {result.spots.map((s, i) => (
                    <li key={i} className={s.is_finish ? 'text-amber-300' : s.is_near_fall ? 'text-gray-200' : ''}>
                      {spotLine(result, s)}
                    </li>
                  ))}
                </ol>
              </details>
            )}
          </section>
        )}

        {view && view.history.length > 0 && (
          <section aria-label="Earlier dream matches">
            <SectionHeading as="h3" variant="subtle">Earlier dream matches</SectionHeading>
            <ul className="mt-1 space-y-1 text-xs">
              {view.history.map(h => (
                <li key={h.id}>
                  <button type="button" onClick={() => openPast(h.id)} className="text-left text-gray-300 hover:text-white">
                    {matchupLine(h)}: {h.result}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  );
}
