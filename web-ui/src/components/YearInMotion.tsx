import { useEffect, useState } from 'react';
import { api, type Motion } from '../api/client';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const SHOWN = 10, ROW = 26, STEP_MS = 450;

/** One hue a name, always the same one, so the eye can follow a bar as it climbs. */
function hue(id: string): number {
  let n = 0;
  for (const ch of id) n = (n * 31 + ch.charCodeAt(0)) % 360;
  return n;
}

/** A year as a race: the ten most popular wrestlers, or the promotions, one week after another. */
export default function YearInMotion({ worldId, dayKey }: { worldId: string; dayKey?: string | null }) {
  const [data, setData] = useState<Motion | null>(null);
  const [year, setYear] = useState<string | undefined>();
  const [kind, setKind] = useState<'people' | 'promotions'>('people');
  const [at, setAt] = useState(0);
  const [playing, setPlaying] = useState(false);
  const newest = dayKey?.slice(0, 7);
  useEffect(() => {
    const controller = new AbortController();
    api.getMotion(worldId, year, controller.signal)
      .then(found => {
        if (controller.signal.aborted || !Array.isArray(found?.weeks)) return;
        setData(found);
        setAt(Math.max(0, found.weeks.length - 1));
        setPlaying(false);
      })
      .catch(() => { /* no race yet */ });
    return () => controller.abort();
  }, [worldId, year, newest]);

  const last = (data?.weeks.length ?? 0) - 1;
  const running = playing && at < last;
  useEffect(() => {
    if (!running) return;
    const timer = setTimeout(() => setAt(n => n + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [running, at]);

  if (!data || data.weeks.length < 2) return null;
  const week = data.weeks[Math.min(at, last)];
  const rows = week[kind].slice(0, SHOWN);
  // Everybody who's ever in the race keeps one element, so a bar slides instead of jumping.
  const everybody = [...new Set(data.weeks.flatMap(w => w[kind].slice(0, SHOWN).map(([id]) => id)))].sort();

  return (
    <section aria-labelledby="motion" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="motion" className="font-medium text-white">{data.year} in motion</h3>
        <div className="flex gap-2">
          <select aria-label="Whose race" value={kind} onChange={e => setKind(e.target.value as 'people' | 'promotions')}
            className="rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200">
            <option value="people">Most popular wrestlers</option>
            <option value="promotions">Leading promotions</option>
          </select>
          {data.years.length > 1 && (
            <select aria-label="Year" value={data.year ?? ''} onChange={e => setYear(e.target.value)}
              className="rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200">
              {data.years.map(y => <option key={y} value={y}>{y}</option>)}
            </select>
          )}
        </div>
      </div>
      <p className="text-xs text-gray-400">Week of {week.date}</p>
      <ol className="relative overflow-hidden" style={{ height: Math.min(SHOWN, Math.max(...data.weeks.map(w => w[kind].length))) * ROW }}>
        {everybody.map(id => {
          const place = rows.findIndex(([other]) => other === id);
          const value = place >= 0 ? rows[place][1] : 0;
          return (
            <li key={id} aria-hidden={place < 0} className="absolute inset-x-0 flex items-center gap-2 text-xs motion-safe:transition-all motion-safe:duration-300"
              style={{ transform: `translateY(${(place >= 0 ? place : SHOWN) * ROW}px)`, height: ROW, opacity: place >= 0 ? 1 : 0 }}>
              <span className="w-28 shrink-0 truncate text-right text-gray-200 sm:w-40">{data.names[id] ?? ''}</span>
              <span className="h-4 rounded-r motion-safe:transition-all motion-safe:duration-300"
                style={{ width: `calc((100% - 13rem) * ${value / 100})`, backgroundColor: `hsl(${hue(id)} 50% 48%)` }} />
              <span className="text-gray-400">{place >= 0 ? value : ''}</span>
            </li>
          );
        })}
      </ol>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={button} onClick={() => { if (at >= last) setAt(0); setPlaying(!running); }}>{running ? 'Pause' : 'Play'}</button>
        <input type="range" min={0} max={last} value={at} aria-label="Week" aria-valuetext={week.date} className="flex-1"
          onChange={e => { setPlaying(false); setAt(Number(e.target.value)); }} />
      </div>
    </section>
  );
}
