import { useState } from 'react';
import { api, type FranchiseGuidance, type FranchiseMode } from '../api/client';
import type { FranchisePartProps } from './FranchisePanel';

const MODES: { key: FranchiseMode; label: string; note: string }[] = [
  { key: 'cards', label: 'Off', note: 'You run everything. In a shared world, empty cards are still filled if the clock runs out.' },
  { key: 'away', label: 'When I\'m away', note: 'It runs the whole franchise whenever the world moves on without you.' },
  { key: 'on', label: 'Always', note: 'It runs the whole franchise every day. You can still step in at any time.' },
];
const FACTORS: Record<string, string> = {
  money: 'Money', quality: 'Match quality', stars: 'Star power', prestige: 'Prestige', loyalty: 'The locker room',
  youth: 'Young talent', growth: 'Growth', tradition: 'Tradition',
};
const PEOPLE: { key: 'build_around' | 'protect' | 'avoid'; label: string; note: string }[] = [
  { key: 'build_around', label: 'Build around', note: 'Pushed, featured and kept' },
  { key: 'protect', label: 'Protect', note: 'Rarely lose, never traded away' },
  { key: 'avoid', label: 'Never sign', note: 'Whatever the price' },
];
const LIMITS: { key: 'cash_floor' | 'payroll_max' | 'salary_max' | 'roster_min' | 'roster_max'; label: string }[] = [
  { key: 'cash_floor', label: 'Cash to keep ($)' }, { key: 'payroll_max', label: 'Most payroll a week ($)' },
  { key: 'salary_max', label: 'Most for one wrestler a week ($)' }, { key: 'roster_min', label: 'Smallest roster' },
  { key: 'roster_max', label: 'Largest roster' },
];
const field = 'max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';
const button = 'rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const chosen = 'rounded border border-amber-500 bg-amber-900 px-3 py-1 text-xs font-semibold text-amber-100 disabled:opacity-40';

/** How the franchise should think: when it runs itself, what matters, its limits, its people, and what it asks first. */
export default function FranchiseGuidanceForm({ desk, busy, act, federationId }: FranchisePartProps) {
  const [draft, setDraft] = useState<FranchiseGuidance>(desk.guidance);
  const [names, setNames] = useState(desk.people);
  const [saved, setSaved] = useState(false);

  const change = (part: Partial<FranchiseGuidance>) => { setSaved(false); setDraft({ ...draft, ...part }); };
  const mode = MODES.find(m => m.key === desk.mode) ?? MODES[0];
  const everyone = [...desk.choices.roster, ...desk.choices.free_agents];
  const toggle = (kind: string) => change({
    ask_me: draft.ask_me.includes(kind) ? draft.ask_me.filter(k => k !== kind) : [...draft.ask_me, kind],
  });
  const save = async () => {
    const ok = await act(() => api.setFranchiseGuidance(federationId, { guidance: { ...draft } }));
    setSaved(ok);
  };

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-4" aria-labelledby="guidance-heading">
      <h3 id="guidance-heading" className="text-sm font-semibold text-amber-300">Autopilot and guidance</h3>
      <fieldset className="space-y-1">
        <legend className="text-xs text-gray-400">Run itself</legend>
        <div className="flex flex-wrap gap-2">
          {MODES.map(m => (
            <button key={m.key} type="button" aria-pressed={desk.mode === m.key} disabled={busy}
              className={desk.mode === m.key ? chosen : button}
              onClick={() => act(() => api.setFranchiseGuidance(federationId, { mode: m.key }))}>
              {m.label}
            </button>
          ))}
        </div>
        <p className="text-xs text-gray-400">{mode.note}</p>
      </fieldset>

      <fieldset className="space-y-2">
        <legend className="text-xs text-gray-400">What matters most, from 0 to 10</legend>
        <div className="grid gap-x-6 gap-y-2 sm:grid-cols-2">
          {desk.factors.map(f => (
            <label key={f} className="flex items-center gap-3 text-sm text-gray-200">
              <span className="w-28 shrink-0">{FACTORS[f] ?? f}</span>
              <input type="range" min={0} max={10} step={1} value={draft.priorities[f] ?? 5} className="min-w-0 flex-1 accent-amber-500"
                onChange={e => change({ priorities: { ...draft.priorities, [f]: Number(e.target.value) } })} />
              <span className="w-5 text-right text-xs text-gray-400">{draft.priorities[f] ?? 5}</span>
            </label>
          ))}
          <label className="flex items-center gap-3 text-sm text-gray-200">
            <span className="w-28 shrink-0">Boldness</span>
            <input type="range" min={0} max={10} step={1} value={draft.boldness} className="min-w-0 flex-1 accent-amber-500"
              onChange={e => change({ boldness: Number(e.target.value) })} />
            <span className="w-5 text-right text-xs text-gray-400">{draft.boldness}</span>
          </label>
        </div>
      </fieldset>

      <fieldset className="space-y-2">
        <legend className="text-xs text-gray-400">Limits it never passes</legend>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {LIMITS.map(l => (
            <label key={l.key} className="block text-xs text-gray-400">
              {l.label}
              <input type="number" min={0} value={draft.limits[l.key] ?? ''} placeholder="No limit" className={`${field} mt-1 block w-full`}
                onChange={e => change({
                  limits: { ...draft.limits, [l.key]: e.target.value === '' && l.key.endsWith('_max') && l.key !== 'roster_max' ? null : Number(e.target.value) },
                })} />
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset className="space-y-2">
        <legend className="text-xs text-gray-400">People</legend>
        {PEOPLE.map(list => (
          <div key={list.key} className="flex flex-wrap items-center gap-2 text-sm">
            <label className="flex items-center gap-2 text-gray-200">
              <span className="w-28">{list.label}</span>
              <select value="" className={field} title={list.note}
                onChange={e => {
                  const who = everyone.find(w => w.id === e.target.value);
                  if (!who || draft[list.key].includes(who.id)) return;
                  setNames({ ...names, [who.id]: who.name });
                  change({ [list.key]: [...draft[list.key], who.id] });
                }}>
                <option value="">Add someone…</option>
                {(list.key === 'avoid' ? everyone : desk.choices.roster).map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            </label>
            {draft[list.key].map(id => (
              <button key={id} type="button" className={button} aria-label={`Remove ${names[id] ?? 'them'} from ${list.label}`}
                onClick={() => change({ [list.key]: draft[list.key].filter(i => i !== id) })}>
                {names[id] ?? 'Someone'} ✕
              </button>
            ))}
          </div>
        ))}
      </fieldset>

      <fieldset className="space-y-2">
        <legend className="text-xs text-gray-400">Ask me first about</legend>
        <div className="grid gap-1 sm:grid-cols-2">
          {Object.entries(desk.kinds).map(([kind, label]) => (
            <label key={kind} className="flex items-center gap-2 text-sm text-gray-200">
              <input type="checkbox" checked={draft.ask_me.includes(kind)} onChange={() => toggle(kind)} />
              {label}
            </label>
          ))}
        </div>
        <label className="flex flex-wrap items-center gap-2 text-sm text-gray-200">
          If I don't answer in
          <input type="number" min={1} max={60} value={draft.answer_days} aria-label="Days to answer" className={`${field} w-16`}
            onChange={e => change({ answer_days: Number(e.target.value) })} />
          days,
          <select value={draft.if_no_answer} aria-label="With no answer" className={field}
            onChange={e => change({ if_no_answer: e.target.value as 'decide' | 'leave' })}>
            <option value="decide">decide for me</option>
            <option value="leave">leave it</option>
          </select>
        </label>
      </fieldset>

      <label className="block text-xs text-gray-400">
        Notes to yourself
        <textarea value={draft.notes} maxLength={600} rows={2} className={`${field} mt-1 block w-full`}
          onChange={e => change({ notes: e.target.value })} />
      </label>
      <div className="flex items-center gap-3">
        <button type="button" className={button} disabled={busy} onClick={save}>Save guidance</button>
        {saved && <span role="status" className="text-xs text-green-400">Saved.</span>}
        <span className="text-xs text-gray-500">Only you can see this.</span>
      </div>
    </section>
  );
}
