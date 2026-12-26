import { useEffect, useState } from 'react';
import { api, type CinematicOptions } from '../api/client';

const select = 'w-full bg-surface border border-gray-700 rounded p-2 text-white text-sm';

/** Film this match off site: pick a story that suits these people and a place to shoot it. */
export default function CinematicPicker({ showId, wrestlerIds, value, onChange }: {
  showId: string; wrestlerIds: string[]; value: { story: string; place: string } | null;
  onChange: (next: { story: string; place: string } | null) => void;
}) {
  const [options, setOptions] = useState<CinematicOptions | null>(null);
  const on = value !== null;
  const people = wrestlerIds.join(',');
  useEffect(() => {
    if (!on) return;
    const controller = new AbortController();
    api.getCinematicOptions(showId, people.split(','), controller.signal)
      .then(data => { if (!controller.signal.aborted && Array.isArray(data?.stories)) setOptions(data); })
      .catch(() => { /* the choices still work without the hints */ });
    return () => controller.abort();
  }, [on, showId, people]);

  const place = options?.places.find(p => p.id === value?.place);
  const story = options?.stories.find(s => s.id === value?.story);
  return (
    <div className="space-y-2">
      <label className="flex items-center gap-2 text-sm text-gray-400 cursor-pointer">
        <input type="checkbox" checked={on} onChange={e => onChange(e.target.checked ? { story: 'score', place: 'arena' } : null)}
          className="rounded bg-surface border-gray-700" />
        Film it off site (no crowd, rated on the story)
      </label>
      {on && options && (
        <div className="grid grid-cols-2 gap-2">
          <select aria-label="Story" className={select} value={value.story} onChange={e => onChange({ ...value, story: e.target.value })}>
            {options.stories.map(s => <option key={s.id} value={s.id}>{s.label} ({s.fit})</option>)}
          </select>
          <select aria-label="Place" className={select} value={value.place} onChange={e => onChange({ ...value, place: e.target.value })}>
            {options.places.map(p => <option key={p.id} value={p.id}>{p.label} (${p.cost.toLocaleString()})</option>)}
          </select>
          <p className="col-span-2 text-xs text-gray-500">
            {story && `Works best with ${story.wants}. `}
            {place && value && place.suits.includes(value.story) && 'The place suits the story. '}
            Nobody gets hurt, and whoever you pick to win wins.
            {options.shown_lately > 0 && ` You've shown ${options.shown_lately} in the last half a year, and each one takes half a star off.`}
          </p>
        </div>
      )}
    </div>
  );
}
