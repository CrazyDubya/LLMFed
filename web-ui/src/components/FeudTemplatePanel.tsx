import { useState } from 'react';
import { api, type FeudPlan, type FeudTemplateKind } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import FeudPlanList from './FeudPlanList';

const KINDS: { value: FeudTemplateKind; label: string }[] = [
  { value: 'revenge', label: 'Revenge' }, { value: 'jealousy', label: 'Jealousy' },
  { value: 'underdog', label: 'Underdog' }, { value: 'betrayal', label: 'Betrayal' },
];

interface Props {
  federationId: string;
  roster: { id: string; name: string }[];
  onStarted: () => void;
}

/** Pick a kind of feud and two wrestlers, see the beats on the calendar, then start it. Nothing is booked. */
export default function FeudTemplatePanel({ federationId, roster, onStarted }: Props) {
  const [kind, setKind] = useState<FeudTemplateKind>('revenge');
  const [a, setA] = useState('');
  const [b, setB] = useState('');
  const [plan, setPlan] = useState<FeudPlan | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  if (roster.length < 2) return null;
  const run = async (start: boolean) => {
    if (!a || !b) { setNote('Pick both wrestlers.'); return; }
    setBusy(true);
    setNote('');
    try {
      if (start) {
        const out = await api.startFeudTemplate(federationId, kind, a, b);
        setPlan(null);
        setNote(`Started "${out.name}". Its plan is on the feud's page; nothing is booked yet.`);
        onStarted();
      } else {
        setPlan(await api.previewFeudTemplate(federationId, kind, a, b));
      }
    } catch (err) {
      setNote(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  const select = 'rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100';

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3" aria-labelledby="feud-template-heading">
      <h3 id="feud-template-heading" className="text-sm font-semibold text-amber-300">Plan a feud from a template</h3>
      <div className="flex flex-wrap items-end gap-2 text-xs text-gray-400">
        <label className="flex flex-col gap-1">Kind
          <select value={kind} onChange={e => { setKind(e.target.value as FeudTemplateKind); setPlan(null); }} className={select}>
            {KINDS.map(k => <option key={k.value} value={k.value}>{k.label}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">Protagonist
          <select value={a} onChange={e => { setA(e.target.value); setPlan(null); }} className={select}>
            <option value="">Pick one</option>
            {roster.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">Antagonist
          <select value={b} onChange={e => { setB(e.target.value); setPlan(null); }} className={select}>
            <option value="">Pick one</option>
            {roster.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        </label>
        <button type="button" disabled={busy} onClick={() => run(false)}
          className="rounded border border-gray-700 px-3 py-1.5 text-gray-200 hover:border-gray-500 disabled:opacity-50">Show the plan</button>
      </div>
      {plan && (
        <div className="space-y-2">
          <p className="text-xs text-gray-400">
            {plan.label}: "{plan.name}"{plan.destination ? `, ending at ${plan.destination.name} on ${plan.destination.date}` : ', with no PPV far enough ahead to end on'}.
          </p>
          <FeudPlanList plan={plan} />
          <button type="button" disabled={busy} onClick={() => run(true)}
            className="rounded bg-amber-600 px-3 py-1.5 text-xs font-semibold text-black hover:bg-amber-500 disabled:opacity-50">Start this feud</button>
        </div>
      )}
      {note && <p role="status" className="text-xs text-gray-300">{note}</p>}
    </section>
  );
}
