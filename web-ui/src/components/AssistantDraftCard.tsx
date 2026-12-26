import { useState } from 'react';
import { api, type AssistantDraft } from '../api/client';
import { getErrorMessage } from '../utils/errors';

/** Does what a draft says, through the same calls as doing it by hand. Returns what came of it. */
async function carryOut(federationId: string, draft: AssistantDraft): Promise<string> {
  if (draft.kind === 'offer') {
    const { renewal_id, salary_weekly, length_weeks, clauses } = draft.body;
    const row = await api.offerRenewal(renewal_id, salary_weekly, length_weeks, clauses);
    return row.outcome ?? 'Offer made.';
  }
  if (draft.kind === 'talk') {
    const talk = await api.holdTalk(federationId, draft.body);
    return talk.reply || 'You had the talk.';
  }
  const plan = await api.startFeudTemplate(
    federationId, draft.body.kind, draft.body.protagonist_id, draft.body.antagonist_id);
  return `${plan.name} has started.`;
}

/** One thing the assistant set up, waiting for the promoter's confirm. */
export default function AssistantDraftCard({ federationId, draft }: { federationId: string; draft: AssistantDraft }) {
  const [state, setState] = useState<'ready' | 'busy' | 'done' | 'dropped'>('ready');
  const [note, setNote] = useState('');

  if (state === 'dropped') return null;

  async function confirm() {
    setState('busy');
    try {
      setNote(await carryOut(federationId, draft));
      setState('done');
    } catch (err) {
      setNote(getErrorMessage(err));
      setState('ready');
    }
  }

  return (
    <div className="space-y-1 rounded border border-amber-900 p-2" data-testid="assistant-draft">
      <p className="text-xs text-amber-100">{draft.label}</p>
      <p className="text-xs text-gray-400">{draft.why}</p>
      {draft.steps && (
        <ol className="list-decimal pl-4 text-xs text-gray-300">{draft.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
      )}
      {note && <p role={state === 'done' ? 'status' : 'alert'} className={`text-xs ${state === 'done' ? 'text-green-300' : 'text-red-400'}`}>{note}</p>}
      {state !== 'done' && (
        <div className="flex gap-2">
          <button type="button" disabled={state === 'busy'} onClick={() => { void confirm(); }}
            className="rounded bg-amber-700 px-2 py-1 text-xs text-white hover:bg-amber-600 disabled:opacity-50">
            {draft.confirm}
          </button>
          <button type="button" disabled={state === 'busy'} onClick={() => setState('dropped')}
            className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-300 hover:border-gray-500">
            Not now
          </button>
        </div>
      )}
    </div>
  );
}
