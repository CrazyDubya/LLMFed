import { useState, type ReactNode } from 'react';
import { SectionHeading } from '../../components/ui';
import type {
  FederationVision,
  PlannedStorylineInput,
  PlannedStorylineType,
  PushTier,
  VisionPlannedStoryline,
  VisionTitlePipeline,
  VisionUpdateInput,
} from '../../api/client';
import {
  MAX_CHALLENGERS,
  STORYLINE_TYPE_LABELS,
  rosterPeople,
  storylinesForSave,
  type Person,
} from '../../utils/creativePlan';

type Props = {
  plan: FederationVision | null;
  error: string;
  saving: boolean;
  onSave: (changes: VisionUpdateInput) => Promise<boolean>;
  onRegenerate: () => Promise<boolean>;
  onRetry: () => void;
};

const STATUS_LABELS: Record<string, string> = {
  penciled: 'Penciled in',
  ink: 'In ink',
  delayed: 'Delayed',
  cancelled: 'Cancelled',
};

const DIRECTION_LABELS: Record<string, string> = {
  rising: 'rising',
  established: 'established',
  transitional: 'transitional',
  cooling_off: 'cooling off',
};

function namesOf(s: VisionPlannedStoryline): string {
  return s.wrestlers.map(w => w.name ?? 'Unknown').join(' vs ');
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded border border-gray-800 bg-inset p-4" aria-label={title}>
      <SectionHeading as="h2" variant="subtle" className="mb-3 text-sm">{title}</SectionHeading>
      {children}
    </section>
  );
}

function IdentityEditor({ plan, saving, onSave }: Pick<Props, 'saving' | 'onSave'> & { plan: FederationVision }) {
  const [editing, setEditing] = useState(false);
  const [identity, setIdentity] = useState(plan.identity ?? '');
  const [goal, setGoal] = useState(plan.long_term_goal ?? '');

  if (!editing) {
    return (
      <div className="space-y-1">
        <p className="text-white">{plan.identity || 'No identity set yet.'}</p>
        <p className="text-sm text-gray-400">
          Long-term goal: {plan.long_term_goal || 'none set yet'}
        </p>
        <button type="button" onClick={() => {
          setIdentity(plan.identity ?? '');
          setGoal(plan.long_term_goal ?? '');
          setEditing(true);
        }}
          className="mt-2 rounded border border-gray-700 px-3 py-1 text-xs text-gray-300 hover:border-gray-500">
          Edit identity and goal
        </button>
      </div>
    );
  }
  return (
    <form className="space-y-2" onSubmit={async e => {
      e.preventDefault();
      if (await onSave({ identity, long_term_goal: goal })) setEditing(false);
    }}>
      <label className="block text-xs text-gray-400">
        Identity
        <textarea value={identity} onChange={e => setIdentity(e.target.value)} maxLength={200} rows={2}
          className="mt-1 w-full rounded border border-gray-700 bg-surface p-2 text-sm text-white" />
      </label>
      <label className="block text-xs text-gray-400">
        Long-term goal
        <textarea value={goal} onChange={e => setGoal(e.target.value)} maxLength={200} rows={2}
          className="mt-1 w-full rounded border border-gray-700 bg-surface p-2 text-sm text-white" />
      </label>
      <div className="flex gap-2">
        <button type="submit" disabled={saving}
          className="rounded bg-amber-700 px-3 py-1 text-xs text-white hover:bg-amber-600 disabled:bg-gray-700">
          Save
        </button>
        <button type="button" onClick={() => setEditing(false)}
          className="rounded border border-gray-700 px-3 py-1 text-xs text-gray-300">
          Cancel
        </button>
      </div>
    </form>
  );
}

function TierBoard({ plan, saving, onSave }: Pick<Props, 'saving' | 'onSave'> & { plan: FederationVision }) {
  const move = (wrestlerId: string, tier: string) => {
    if (tier) void onSave({ tiers: { [wrestlerId]: tier as PushTier } });
  };
  const tierSelect = (wrestlerId: string, name: string, current: string) => (
    <select aria-label={`Tier for ${name}`} value={current} disabled={saving}
      onChange={e => move(wrestlerId, e.target.value)}
      className="rounded border border-gray-700 bg-surface px-1 py-0.5 text-xs text-gray-300">
      {current === '' && <option value="">Choose a tier</option>}
      {plan.tiers.map(t => <option key={t.tier} value={t.tier}>{t.label}</option>)}
    </select>
  );
  return (
    <div className="space-y-3">
      {plan.tiers.map(t => (
        <div key={t.tier}>
          <p className="text-xs text-gray-500">
            <span className="font-semibold text-gray-300">{t.label}</span> · expects popularity around {t.expected_popularity}
          </p>
          {t.wrestlers.length === 0 ? (
            <p className="mt-1 text-xs text-gray-500">Nobody here.</p>
          ) : (
            <ul className="mt-1 space-y-1">
              {t.wrestlers.map(w => (
                <li key={w.id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-surface px-2 py-1">
                  <span className="text-sm text-white">
                    {w.name}
                    <span className="ml-2 text-xs text-gray-500">
                      pop {w.popularity}
                      {w.direction ? ` · ${DIRECTION_LABELS[w.direction] ?? w.direction}` : ''}
                      {w.protected ? ' · protected' : ''}
                      {w.is_injured ? ' · injured' : ''}
                    </span>
                    {w.drift && (
                      <span className={`ml-2 rounded px-1.5 py-0.5 text-xs ${w.drift === 'hot'
                        ? 'bg-amber-900/50 text-amber-300' : 'bg-sky-900/50 text-sky-300'}`}>
                        {w.drift === 'hot' ? 'Hotter than this spot' : 'Colder than this spot'}
                      </span>
                    )}
                  </span>
                  {tierSelect(w.id, w.name, t.tier)}
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
      {plan.unplaced.length > 0 && (
        <div>
          <p className="text-xs font-semibold text-gray-300">Not placed yet</p>
          <ul className="mt-1 space-y-1">
            {plan.unplaced.map(p => (
              <li key={p.id} className="flex items-center justify-between gap-2 rounded bg-surface px-2 py-1">
                <span className="text-sm text-white">{p.name}</span>
                {tierSelect(p.id, p.name ?? 'this wrestler', '')}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function PipelineRow({ pipeline, people, saving, onSave }: {
  pipeline: VisionTitlePipeline;
  people: Person[];
  saving: boolean;
  onSave: Props['onSave'];
}) {
  const [adding, setAdding] = useState('');
  const ids = pipeline.next_challengers.map(c => c.id);
  const setLine = (next: string[]) => onSave({ title_pipelines: { [pipeline.championship_id]: { next_challengers: next } } });
  const candidates = people.filter(p => p.id !== pipeline.holder_id && !ids.includes(p.id));
  const full = ids.length >= MAX_CHALLENGERS;
  return (
    <li className="rounded bg-surface p-2" aria-label={pipeline.name}>
      <p className="text-sm text-white">
        {pipeline.name}
        <span className="ml-2 text-xs text-gray-500">
          {pipeline.holder_name ? `held by ${pipeline.holder_name}` : 'vacant'}
          {pipeline.planned_reign_weeks ? ` · planned reign ${pipeline.planned_reign_weeks} weeks` : ''}
        </span>
      </p>
      {ids.length === 0 ? (
        <p className="mt-1 text-xs text-gray-500">No one lined up yet.</p>
      ) : (
        <ol className="mt-1 space-y-1">
          {pipeline.next_challengers.map((c, i) => (
            <li key={c.id} className="flex items-center justify-between gap-2 text-sm text-gray-200">
              <span>{i + 1}. {c.name ?? 'Unknown'}</span>
              <span className="flex gap-1">
                {i > 0 && (
                  <button type="button" disabled={saving} aria-label={`Move ${c.name} up`}
                    onClick={() => { const next = [...ids]; [next[i - 1], next[i]] = [next[i], next[i - 1]]; void setLine(next); }}
                    className="rounded border border-gray-700 px-2 text-xs text-gray-300 disabled:opacity-50">Up</button>
                )}
                <button type="button" disabled={saving} aria-label={`Remove ${c.name}`}
                  onClick={() => void setLine(ids.filter(id => id !== c.id))}
                  className="rounded border border-gray-700 px-2 text-xs text-gray-300 disabled:opacity-50">Remove</button>
              </span>
            </li>
          ))}
        </ol>
      )}
      {full ? (
        <p className="mt-1 text-xs text-gray-500">The line is full ({MAX_CHALLENGERS} challengers).</p>
      ) : (
        <div className="mt-2 flex gap-2">
          <select aria-label={`Add challenger for ${pipeline.name}`} value={adding} onChange={e => setAdding(e.target.value)}
            className="flex-1 rounded border border-gray-700 bg-surface px-1 py-0.5 text-xs text-gray-300">
            <option value="">Add a challenger</option>
            {candidates.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button type="button" disabled={saving || !adding}
            onClick={async () => { if (await setLine([...ids, adding])) setAdding(''); }}
            className="rounded bg-amber-700 px-3 py-0.5 text-xs text-white disabled:bg-gray-700">Add</button>
        </div>
      )}
    </li>
  );
}

function StorylinePlanner({ plan, people, saving, onSave }: Pick<Props, 'saving' | 'onSave'> & {
  plan: FederationVision;
  people: Person[];
}) {
  const [first, setFirst] = useState('');
  const [second, setSecond] = useState('');
  const [type, setType] = useState<PlannedStorylineType>('feud');
  const [ppv, setPpv] = useState('');
  const rosterIds = new Set(people.map(p => p.id));
  const current = storylinesForSave(plan, rosterIds);
  const saveAll = (next: PlannedStorylineInput[]) => onSave({ planned_storylines: next });

  // Index into `current` for each displayed storyline (entries that can't be kept get -1).
  let kept = 0;
  const shown = plan.planned_storylines.map(s => {
    const ids = s.wrestlers.map(w => w.id).filter(id => rosterIds.has(id));
    return { s, at: ids.length >= 2 ? kept++ : -1 };
  });
  const groups: { key: string; title: string; items: typeof shown }[] = [
    ...plan.upcoming_ppvs.map(p => ({
      key: p.id,
      title: `${p.name} (${p.scheduled_date})${p.is_crown_jewel ? ' · crown jewel' : ''}`,
      items: shown.filter(x => x.s.target_ppv_name && x.s.target_ppv_id === p.id),
    })),
    { key: 'none', title: 'Not aimed at a PPV yet', items: shown.filter(x => !x.s.target_ppv_name) },
  ].filter(g => g.items.length > 0);

  const add = async () => {
    const ok = await saveAll([...current, {
      wrestler_ids: [first, second], type, status: 'penciled', target_ppv_id: ppv || null,
    }]);
    if (ok) { setFirst(''); setSecond(''); setPpv(''); }
  };

  return (
    <div className="space-y-3">
      {groups.length === 0 && <p className="text-xs text-gray-500">No feuds planned yet.</p>}
      {groups.map(g => (
        <div key={g.key}>
          <p className="text-xs font-semibold text-gray-300">{g.title}</p>
          <ul className="mt-1 space-y-1">
            {g.items.map(({ s, at }) => (
              <li key={s.index} className="flex flex-wrap items-center justify-between gap-2 rounded bg-surface px-2 py-1"
                aria-label={namesOf(s)}>
                <span className="text-sm text-white">
                  {namesOf(s)}
                  <span className="ml-2 text-xs text-gray-500">
                    {s.type ? STORYLINE_TYPE_LABELS[s.type] ?? s.type : 'Feud'} · {STATUS_LABELS[s.status ?? 'penciled'] ?? s.status}
                  </span>
                </span>
                {at >= 0 && (
                  <span className="flex gap-1">
                    {(s.status ?? 'penciled') === 'penciled' && (
                      <button type="button" disabled={saving}
                        onClick={() => void saveAll(current.map((c, i) => i === at ? { ...c, status: 'ink' } : c))}
                        className="rounded border border-gray-700 px-2 text-xs text-gray-300 disabled:opacity-50">Ink it</button>
                    )}
                    <button type="button" disabled={saving}
                      onClick={() => void saveAll(current.filter((_, i) => i !== at))}
                      className="rounded border border-gray-700 px-2 text-xs text-gray-300 disabled:opacity-50">Drop</button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <div className="flex flex-wrap gap-2 border-t border-gray-800 pt-3">
        <select aria-label="First wrestler" value={first} onChange={e => setFirst(e.target.value)}
          className="rounded border border-gray-700 bg-surface px-1 py-0.5 text-xs text-gray-300">
          <option value="">First wrestler</option>
          {people.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select aria-label="Second wrestler" value={second} onChange={e => setSecond(e.target.value)}
          className="rounded border border-gray-700 bg-surface px-1 py-0.5 text-xs text-gray-300">
          <option value="">Second wrestler</option>
          {people.filter(p => p.id !== first).map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select aria-label="Storyline type" value={type} onChange={e => setType(e.target.value as PlannedStorylineType)}
          className="rounded border border-gray-700 bg-surface px-1 py-0.5 text-xs text-gray-300">
          {(Object.keys(STORYLINE_TYPE_LABELS) as PlannedStorylineType[]).map(t => (
            <option key={t} value={t}>{STORYLINE_TYPE_LABELS[t]}</option>
          ))}
        </select>
        <select aria-label="Aim at PPV" value={ppv} onChange={e => setPpv(e.target.value)}
          className="rounded border border-gray-700 bg-surface px-1 py-0.5 text-xs text-gray-300">
          <option value="">No PPV yet</option>
          {plan.upcoming_ppvs.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <button type="button" disabled={saving || !first || !second || first === second} onClick={() => void add()}
          className="rounded bg-amber-700 px-3 py-0.5 text-xs text-white disabled:bg-gray-700">Plan it</button>
      </div>
    </div>
  );
}

export default function CreativeTab({ plan, error, saving, onSave, onRegenerate, onRetry }: Props) {
  const [confirming, setConfirming] = useState(false);

  if (!plan) {
    return error ? (
      <div role="alert" className="rounded border border-red-800 bg-red-950/40 p-3 text-sm text-red-300">
        {error}
        <button type="button" onClick={onRetry} className="ml-3 underline">Try again</button>
      </div>
    ) : (
      <p className="text-sm text-gray-500">Loading the creative plan…</p>
    );
  }

  const people = rosterPeople(plan);
  const short = plan.roster_size < plan.min_roster;

  return (
    <div className="space-y-4">
      {error && (
        <p role="alert" className="rounded border border-red-800 bg-red-950/40 p-2 text-sm text-red-300">{error}</p>
      )}

      <Section title="Identity">
        <IdentityEditor key={`${plan.identity}|${plan.long_term_goal}`} plan={plan} saving={saving} onSave={onSave} />
        <div className="mt-3 border-t border-gray-800 pt-3">
          {confirming ? (
            <div className="flex flex-wrap items-center gap-2 text-xs text-gray-300">
              <span>Redrafting replaces the tiers, title lines and planned feuds. The log stays.</span>
              <button type="button" disabled={saving}
                onClick={async () => { if (await onRegenerate()) setConfirming(false); }}
                className="rounded bg-red-800 px-3 py-1 text-white disabled:bg-gray-700">Redraft it</button>
              <button type="button" onClick={() => setConfirming(false)}
                className="rounded border border-gray-700 px-3 py-1">Keep this plan</button>
            </div>
          ) : (
            <button type="button" onClick={() => setConfirming(true)}
              className="rounded border border-gray-700 px-3 py-1 text-xs text-gray-300 hover:border-gray-500">
              Redraft plan
            </button>
          )}
        </div>
      </Section>

      {short && (
        <p className="rounded border border-gray-800 bg-inset p-3 text-sm text-gray-300">
          You have {plan.roster_size} of the {plan.min_roster} wrestlers the plan needs. Sign more and it fills itself in.
        </p>
      )}

      {plan.drift_warnings.length > 0 && (
        <Section title={`Drift (${plan.drift_warnings.length})`}>
          <ul className="space-y-1">
            {plan.drift_warnings.map(w => (
              <li key={w.wrestler_id} className="text-sm text-amber-200">{w.message}</li>
            ))}
          </ul>
        </Section>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Section title="Push tiers">
          <TierBoard plan={plan} saving={saving} onSave={onSave} />
        </Section>
        <div className="space-y-4">
          <Section title="Title lines">
            {plan.title_pipelines.length === 0 ? (
              <p className="text-xs text-gray-500">No active titles.</p>
            ) : (
              <ul className="space-y-2">
                {plan.title_pipelines.map(p => (
                  <PipelineRow key={p.championship_id} pipeline={p} people={people} saving={saving} onSave={onSave} />
                ))}
              </ul>
            )}
          </Section>
          <Section title="Planned feuds">
            <StorylinePlanner plan={plan} people={people} saving={saving} onSave={onSave} />
          </Section>
        </div>
      </div>

      <Section title="What changed">
        {plan.adaptation_log.length === 0 ? (
          <p className="text-xs text-gray-500">Nothing yet.</p>
        ) : (
          <ul className="space-y-1">
            {plan.adaptation_log.map((entry, i) => (
              <li key={i} className="text-sm text-gray-300">
                {entry.date && <span className="mr-2 text-xs text-gray-500">{entry.date}</span>}
                {entry.change}
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
