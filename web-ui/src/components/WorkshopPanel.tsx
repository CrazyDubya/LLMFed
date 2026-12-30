import { SectionHeading } from './ui';
import { useMemo, useState, type ChangeEvent, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, type ImportReport, type NewWrestlerRequest, type RosterFile, type WorkshopTitle, type WorkshopView,
  type WorkshopWrestler,
} from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface WorkshopPanelProps {
  federationId: string;
  /** Changes when the day moves on, so the weekly allowance is read again. */
  dayKey?: string | null;
}

const field = 'w-full bg-surface border border-gray-700 rounded px-2 py-1 text-sm text-gray-100';
const button = 'px-3 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const primary = 'px-3 py-1 rounded bg-amber-600 text-xs font-semibold text-black hover:bg-amber-500 disabled:opacity-40';

const STAT_LABELS: Record<string, string> = {
  power: 'Power', speed: 'Speed', technical: 'Technical', aerial: 'Aerial', brawling: 'Brawling',
  submission: 'Submission', stamina: 'Stamina', toughness: 'Toughness', charisma: 'Charisma',
  mic_skill: 'Mic skill', psychology: 'Psychology', selling: 'Selling',
};

function words(value: string): string {
  return value.replace(/_/g, ' ');
}

function isView(data: unknown): data is WorkshopView {
  return !!data && typeof data === 'object' && Array.isArray((data as WorkshopView).wrestlers)
    && Array.isArray((data as WorkshopView).titles) && !!(data as WorkshopView).rules;
}

function blankWrestler(view: WorkshopView): NewWrestlerRequest {
  const even = Math.floor(view.rules.stat_budget / view.rules.stats.length);
  const start = Math.min(view.rules.stat_max, Math.max(view.rules.stat_min, even));
  return {
    name: '', gender: view.rules.genders[0] ?? 'male', alignment: 'face', weight_class: 'heavyweight', age: 24,
    hometown: '', gimmick: '', catchphrase: '', entrance_music: '', finisher_name: '', finisher_type: 'power',
    stats: Object.fromEntries(view.rules.stats.map(s => [s, start])),
  };
}

function CreateForm({ view, onCreate, busy }: {
  view: WorkshopView; busy: boolean; onCreate: (data: NewWrestlerRequest) => Promise<boolean>;
}) {
  const [form, setForm] = useState<NewWrestlerRequest>(() => blankWrestler(view));
  const { rules } = view;
  const spent = useMemo(() => Object.values(form.stats).reduce((a, b) => a + b, 0), [form.stats]);
  const left = rules.stat_budget - spent;
  const set = (key: keyof NewWrestlerRequest) => (e: ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setForm(f => ({ ...f, [key]: key === 'age' ? Number(e.target.value) : e.target.value }));
  const setStat = (stat: string) => (e: ChangeEvent<HTMLInputElement>) =>
    setForm(f => ({ ...f, stats: { ...f.stats, [stat]: Number(e.target.value) } }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (await onCreate(form)) setForm(blankWrestler(view));
  };

  const full = rules.creates_left <= 0;
  return (
    <form onSubmit={submit} className="space-y-3" aria-labelledby="create-heading">
      <SectionHeading as="h2" variant="panel" id="create-heading" className="text-sm font-semibold text-amber-300">Create a wrestler</SectionHeading>
      <p className="text-xs text-gray-400">
        They join your roster on a one-year starter deal. You can create {rules.creates_left} more this week.
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <label className="text-xs text-gray-400">Name
          <input className={field} required maxLength={rules.text_limits.name} value={form.name} onChange={set('name')} />
        </label>
        <label className="text-xs text-gray-400">Hometown
          <input className={field} maxLength={rules.text_limits.hometown} value={form.hometown ?? ''} onChange={set('hometown')} />
        </label>
        <label className="text-xs text-gray-400">Gender
          <select className={field} value={form.gender} onChange={set('gender')}>
            {rules.genders.map(g => <option key={g} value={g}>{words(g)}</option>)}
          </select>
        </label>
        <label className="text-xs text-gray-400">Alignment
          <select className={field} value={form.alignment} onChange={set('alignment')}>
            {rules.alignments.map(a => <option key={a} value={a}>{a}</option>)}
          </select>
        </label>
        <label className="text-xs text-gray-400">Weight class
          <select className={field} value={form.weight_class} onChange={set('weight_class')}>
            {rules.weight_classes.map(w => <option key={w} value={w}>{words(w)}</option>)}
          </select>
        </label>
        <label className="text-xs text-gray-400">Age
          <input className={field} type="number" min={18} max={50} value={form.age} onChange={set('age')} />
        </label>
        <label className="text-xs text-gray-400">Finisher
          <input className={field} maxLength={rules.text_limits.finisher_name} value={form.finisher_name ?? ''} onChange={set('finisher_name')} />
        </label>
        <label className="text-xs text-gray-400">Finisher type
          <select className={field} value={form.finisher_type} onChange={set('finisher_type')}>
            {rules.finisher_types.map(t => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
        <label className="text-xs text-gray-400">Catchphrase
          <input className={field} maxLength={rules.text_limits.catchphrase} value={form.catchphrase ?? ''} onChange={set('catchphrase')} />
        </label>
        <label className="text-xs text-gray-400">Entrance music
          <input className={field} maxLength={rules.text_limits.entrance_music} value={form.entrance_music ?? ''} onChange={set('entrance_music')} />
        </label>
      </div>
      <label className="block text-xs text-gray-400">Gimmick
        <textarea className={field} rows={2} maxLength={rules.text_limits.gimmick} value={form.gimmick ?? ''} onChange={set('gimmick')} />
      </label>
      <fieldset>
        <legend className="text-xs text-gray-400">
          Stats ({rules.stat_min} to {rules.stat_max} each).{' '}
          <span data-testid="budget-left" className={left < 0 ? 'text-red-400' : 'text-amber-300'}>
            {left < 0 ? `${-left} over the budget of ${rules.stat_budget}` : `${left} of ${rules.stat_budget} points left`}
          </span>
        </legend>
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 mt-1">
          {rules.stats.map(stat => (
            <label key={stat} className="text-xs text-gray-400">{STAT_LABELS[stat] ?? words(stat)}
              <input className={field} type="number" min={rules.stat_min} max={rules.stat_max}
                value={form.stats[stat]} onChange={setStat(stat)} aria-label={`${STAT_LABELS[stat] ?? stat} stat`} />
            </label>
          ))}
        </div>
      </fieldset>
      <button type="submit" className={primary} disabled={busy || full || left < 0 || !form.name.trim()}>
        Create wrestler
      </button>
    </form>
  );
}

function WrestlerRow({ wrestler, view, busy, onSave }: {
  wrestler: WorkshopWrestler; view: WorkshopView; busy: boolean;
  onSave: (id: string, data: Record<string, string>) => Promise<boolean>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const open = () => {
    setDraft({
      name: wrestler.name, gimmick: wrestler.gimmick ?? '', catchphrase: wrestler.catchphrase ?? '',
      hometown: wrestler.hometown ?? '', entrance_music: wrestler.entrance_music ?? '',
      finisher_name: wrestler.finisher_name ?? '', finisher_type: wrestler.finisher_type ?? 'power',
    });
    setEditing(true);
  };
  const set = (key: string) => (e: ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setDraft(d => ({ ...d, [key]: e.target.value }));
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (await onSave(wrestler.id, draft)) setEditing(false);
  };

  return (
    <li className="border-t border-gray-800 pt-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm text-gray-200">
          {wrestler.name} <span className="text-xs text-gray-500">({wrestler.alignment}, {words(wrestler.weight_class)})</span>
        </span>
        {wrestler.is_player ? (
          <span className="text-xs text-gray-500">A player's wrestler</span>
        ) : !editing && (
          <button type="button" className={button} onClick={open} aria-label={`Edit ${wrestler.name}`}>Edit</button>
        )}
      </div>
      {editing && (
        <form onSubmit={save} className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-2">
          {(['name', 'hometown', 'catchphrase', 'entrance_music', 'finisher_name'] as const).map(k => (
            <label key={k} className="text-xs text-gray-400 capitalize">{words(k)}
              <input className={field} maxLength={view.rules.text_limits[k]} value={draft[k]} onChange={set(k)} />
            </label>
          ))}
          <label className="text-xs text-gray-400">Finisher type
            <select className={field} value={draft.finisher_type} onChange={set('finisher_type')}>
              {view.rules.finisher_types.map(t => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
          <label className="text-xs text-gray-400 sm:col-span-2">Gimmick
            <textarea className={field} rows={2} maxLength={view.rules.text_limits.gimmick} value={draft.gimmick} onChange={set('gimmick')} />
          </label>
          <div className="flex gap-2 sm:col-span-2">
            <button type="submit" className={primary} disabled={busy}>Save changes</button>
            <button type="button" className={button} onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </form>
      )}
    </li>
  );
}

function formatWorkshopHolder(title: WorkshopTitle): string {
  if (!title.holder_name) return ', vacant';
  const pair = title.holder2_name ? `${title.holder_name} & ${title.holder2_name}` : title.holder_name;
  return title.holder_team_name ? `, held by ${title.holder_team_name} (${pair})` : `, held by ${pair}`;
}

function TitleRow({ title, view, busy, onSave, onVacate, onRetire }: {
  title: WorkshopTitle; view: WorkshopView; busy: boolean;
  onSave: (id: string, data: { name: string; division: string; weight_class: string | null }) => Promise<boolean>;
  onVacate: (id: string) => Promise<void>;
  onRetire: (id: string) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [confirming, setConfirming] = useState<'retire' | 'vacate' | null>(null);
  const [name, setName] = useState(title.name);
  const [division, setDivision] = useState(title.division ?? 'open');
  const [weight, setWeight] = useState(title.weight_class ?? '');
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (await onSave(title.id, { name, division, weight_class: weight || null })) setEditing(false);
  };
  return (
    <li className="border-t border-gray-800 pt-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm text-gray-200">
          {title.name}{' '}
          {title.is_tag_team && (
            <span className="mr-1 rounded bg-amber-900/40 px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-amber-300">
              Tag
            </span>
          )}
          <span className="text-xs text-gray-500">
            ({title.division ?? 'open'}, prestige {title.prestige}{formatWorkshopHolder(title)})
          </span>
        </span>
        <span className="flex gap-2">
          {!editing && <button type="button" className={button} onClick={() => setEditing(true)} aria-label={`Edit ${title.name}`}>Edit</button>}
          {title.holder_name && (
            confirming === 'vacate' ? (
              <>
                <button
                  type="button"
                  className={button}
                  disabled={busy}
                  onClick={() => {
                    setConfirming(null);
                    void onVacate(title.id);
                  }}
                >
                  Confirm vacate
                </button>
                <button type="button" className={button} onClick={() => setConfirming(null)}>Cancel</button>
              </>
            ) : (
              <button type="button" className={button} onClick={() => setConfirming('vacate')} aria-label={`Vacate ${title.name}`}>Vacate</button>
            )
          )}
          {confirming === 'retire' ? (
            <>
              <button type="button" className={button} disabled={busy} onClick={() => onRetire(title.id)}>Retire for good</button>
              <button type="button" className={button} onClick={() => setConfirming(null)}>Keep it</button>
            </>
          ) : (
            <button type="button" className={button} onClick={() => setConfirming('retire')} aria-label={`Retire ${title.name}`}>Retire</button>
          )}
        </span>
      </div>
      {editing && (
        <form onSubmit={save} className="grid grid-cols-1 sm:grid-cols-3 gap-2 mt-2">
          <label className="text-xs text-gray-400">Title name
            <input className={field} required maxLength={view.rules.text_limits.name} value={name} onChange={e => setName(e.target.value)} />
          </label>
          <label className="text-xs text-gray-400">Division
            <select className={field} value={division} onChange={e => setDivision(e.target.value)}>
              {view.rules.title_divisions.map(d => <option key={d} value={d}>{d}</option>)}
            </select>
          </label>
          <label className="text-xs text-gray-400">Weight class
            <select className={field} value={weight} onChange={e => setWeight(e.target.value)}>
              <option value="">any</option>
              {view.rules.title_weight_classes.map(w => (
                <option key={w} value={w}>{words(w)}{view.rules.title_limits?.[w] ? ` (${view.rules.title_limits[w]})` : ''}</option>
              ))}
            </select>
          </label>
          <div className="flex gap-2 sm:col-span-3">
            <button type="submit" className={primary} disabled={busy}>Save title</button>
            <button type="button" className={button} onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </form>
      )}
    </li>
  );
}

function reportLine(report: ImportReport): string {
  const parts = [`Added ${report.added.length} wrestlers and ${report.titles_added.length} titles.`];
  if (report.scaled_down) parts.push(`${report.scaled_down} had stats over the budget and were scaled down.`);
  const skipped = [...report.skipped, ...report.titles_skipped];
  if (skipped.length) parts.push(`Skipped: ${skipped.map(s => `${s.name} (${s.reason})`).join('; ')}.`);
  return parts.join(' ');
}

/** Create and edit wrestlers and titles, and move the roster between worlds as a JSON file. */
export default function WorkshopPanel({ federationId, dayKey }: WorkshopPanelProps) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState('');
  const [notice, setNotice] = useState('');
  const [newTitle, setNewTitle] = useState('');
  const [newDivision, setNewDivision] = useState('open');
  const [newIsTagTeam, setNewIsTagTeam] = useState(false);

  const queryKey = ['workshop', federationId, dayKey ?? null] as const;
  const query = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getWorkshop(federationId, signal);
      return isView(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  const view = query.data ?? null;
  const error = actionError || (query.isError ? getErrorMessage(query.error) : '');

  const setView = (next: WorkshopView | ((prev: WorkshopView | null) => WorkshopView | null)) => {
    queryClient.setQueryData<WorkshopView | null>(queryKey, prev => {
      const current = prev ?? null;
      return typeof next === 'function' ? next(current) : next;
    });
  };

  const run = async (fn: () => Promise<void>): Promise<boolean> => {
    setBusy(true);
    setActionError('');
    setNotice('');
    try {
      await fn();
      return true;
    } catch (e) {
      setActionError(getErrorMessage(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const create = (data: NewWrestlerRequest) => run(async () => {
    const result = await api.createWrestler(federationId, data);
    if (isView(result)) setView(result);
    setNotice(`${result.wrestler.name} joined the roster.`);
  });

  const saveWrestler = (id: string, data: Record<string, string>) => run(async () => {
    const result = await api.editWrestler(federationId, id, data);
    setView(v => v && ({ ...v, wrestlers: v.wrestlers.map(w => (w.id === id ? result.wrestler : w)) }));
    setNotice('Saved.');
  });

  const addTitle = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api.createTitle(federationId, { name: newTitle, division: newDivision, is_tag_team: newIsTagTeam });
      setNewTitle('');
      setNewIsTagTeam(false);
      await query.refetch();
    });
  };

  const saveTitle = (id: string, data: { name: string; division: string; weight_class: string | null }) => run(async () => {
    const result = await api.editTitle(federationId, id, data);
    setView(v => v && ({ ...v, titles: v.titles.map(t => (t.id === id ? result.title : t)) }));
  });

  const vacate = async (id: string) => {
    await run(async () => {
      const result = await api.vacateTitle(federationId, id);
      if (isView(result)) setView(result);
      setNotice('Title vacated.');
    });
  };

  const retire = async (id: string) => {
    await run(async () => {
      const result = await api.retireTitle(federationId, id);
      if (isView(result)) setView(result);
    });
  };

  const download = () => run(async () => {
    const file = await api.exportRoster(federationId);
    const blob = new Blob([JSON.stringify(file, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${(file.promotion || 'roster').replace(/[^a-z0-9]+/gi, '-').toLowerCase()}-roster.json`;
    link.click();
    URL.revokeObjectURL(url);
  });

  const upload = (e: ChangeEvent<HTMLInputElement>) => {
    const chosen = e.target.files?.[0];
    e.target.value = '';
    if (!chosen) return;
    void run(async () => {
      let parsed: RosterFile;
      try {
        parsed = JSON.parse(await chosen.text()) as RosterFile;
      } catch {
        throw new Error("That file isn't valid JSON.");
      }
      const result = await api.importRoster(federationId, parsed);
      if (isView(result)) setView(result);
      setNotice(reportLine(result.report));
    });
  };

  if (!view) return error ? <p role="alert" className="text-xs text-red-400">{error}</p> : null;
  const { rules } = view;
  return (
    <div className="space-y-4">
      <section className="bg-panel rounded-lg p-4 border border-gray-800">
        <CreateForm view={view} busy={busy} onCreate={create} />
      </section>

      <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="edit-heading">
        <SectionHeading as="h2" variant="panel" id="edit-heading" className="text-sm font-semibold text-amber-300">Your roster</SectionHeading>
        <ul className="space-y-2">
          {view.wrestlers.map(w => <WrestlerRow key={w.id} wrestler={w} view={view} busy={busy} onSave={saveWrestler} />)}
        </ul>
      </section>

      <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="titles-heading">
        <SectionHeading as="h2" variant="panel" id="titles-heading" className="text-sm font-semibold text-amber-300">Titles ({rules.titles} of {rules.max_titles})</SectionHeading>
        <ul className="space-y-2">
          {view.titles.map(t => <TitleRow key={t.id} title={t} view={view} busy={busy} onSave={saveTitle} onVacate={vacate} onRetire={retire} />)}
        </ul>
        <form onSubmit={addTitle} className="flex flex-wrap items-end gap-2 pt-2">
          <label className="text-xs text-gray-400 flex-1 min-w-[12rem]">New title
            <input className={field} required maxLength={rules.text_limits.name} value={newTitle} onChange={e => setNewTitle(e.target.value)} />
          </label>
          <label className="text-xs text-gray-400">Division
            <select className={field} value={newDivision} onChange={e => setNewDivision(e.target.value)}>
              {rules.title_divisions.map(d => <option key={d} value={d}>{d}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-xs text-gray-300 py-1.5 px-1">
            <input
              type="checkbox"
              checked={newIsTagTeam}
              onChange={e => setNewIsTagTeam(e.target.checked)}
              className="rounded border-gray-700 bg-surface text-amber-500 focus:ring-amber-500"
            />
            Tag team title
          </label>
          <button type="submit" className={primary} disabled={busy || rules.titles >= rules.max_titles || !newTitle.trim()}>
            Create title
          </button>
        </form>
      </section>

      <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="file-heading">
        <SectionHeading as="h2" variant="panel" id="file-heading" className="text-sm font-semibold text-amber-300">Roster file</SectionHeading>
        <p className="text-xs text-gray-400">
          Save your roster and titles as a file, or add one from another world. Imported wrestlers start fresh, and stats over the budget are scaled down.
        </p>
        <div className="flex flex-wrap gap-2 items-center">
          <button type="button" className={button} disabled={busy} onClick={() => void download()}>Download roster file</button>
          {rules.imports_allowed ? (
            <label className={`${button} cursor-pointer`}>
              Import a roster file
              <input type="file" accept="application/json,.json" className="sr-only" onChange={upload} aria-label="Roster file to import" />
            </label>
          ) : (
            <span className="text-xs text-gray-500">Imports are off in this shared world.</span>
          )}
        </div>
      </section>

      {notice && <p role="status" className="text-xs text-green-400">{notice}</p>}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </div>
  );
}
