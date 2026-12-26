import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type AssistantEntry, type CardDraftSegment } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';
import AssistantDraftCard from './AssistantDraftCard';

interface AssistantPanelProps {
  federationId: string;
}

const button = 'px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';

const STARTERS = [
  'Why did ratings drop?',
  "Who's ready for a title run?",
  'Plan the road to the next PPV',
  "Who's hurt or unhappy?",
  'How is the money looking?',
  'How are we doing against the rivals?',
  'What do the fans think?',
  'Set up a feud',
  'Whose contract should I renew?',
];

function segmentLine(s: CardDraftSegment): string {
  if (s.kind === 'promo') return `Promo: ${s.wrestler_name ?? 'a wrestler'}`;
  const names = (s.participants ?? []).map(p => p.name).join(' vs ');
  return s.championship_name ? `${names} for the ${s.championship_name}` : names;
}

/** Ask about your promotion; answers come from the world's own records. The assistant sets things up; the promoter confirms. */
export default function AssistantPanel({ federationId }: AssistantPanelProps) {
  const [entries, setEntries] = useState<AssistantEntry[]>([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getAssistant(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted) setEntries(data.entries); })
      .catch(() => { /* an empty history is fine */ });
    return () => controller.abort();
  }, [federationId]);

  useEffect(() => { bottom.current?.scrollIntoView?.({ block: 'end' }); }, [entries.length]);

  const ask = async (text: string) => {
    const q = text.trim();
    if (!q || busy) return;
    setBusy(true);
    setError('');
    try {
      const entry = await api.askAssistant(federationId, q);
      setEntries(prev => [...prev, entry]);
      setQuestion('');
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const clear = async () => {
    if (busy) return;
    setBusy(true);
    try {
      setEntries((await api.clearAssistant(federationId)).entries);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="assistant-heading">
      <div className="flex items-baseline justify-between gap-2">
        <div>
          <SectionHeading as="h2" variant="panel" id="assistant-heading" className="text-sm font-semibold text-amber-300">Booker's assistant</SectionHeading>
          <p className="text-xs text-gray-500">Ask about your promotion, a wrestler, a title, your rivals or the fans. Answers come from the world's records. It can set up an offer, a talk or a feud, and nothing happens until you confirm it.</p>
        </div>
        {entries.length > 0 && <button type="button" className={button} onClick={clear} disabled={busy}>Clear</button>}
      </div>

      <ol className="space-y-3" aria-live="polite">
        {entries.map((e, i) => (
          <li key={`${e.asked_at}-${i}`} className="space-y-1" data-testid="assistant-entry">
            <p className="text-xs text-amber-100">You: {e.question}</p>
            <div className="text-xs text-gray-200 whitespace-pre-line">{e.answer}</div>
            {e.proposal && e.proposal.segments.length > 0 && (
              <div className="border border-gray-700 rounded p-2 space-y-1">
                <p className="text-xs text-gray-400">
                  Proposed card for {e.proposal.show_name} ({e.proposal.game_date})
                  {e.proposal.builds_to ? `, building to ${e.proposal.builds_to}` : ''}:
                </p>
                <ul className="text-xs text-gray-300 list-disc pl-4">
                  {e.proposal.segments.map((s, j) => <li key={j}>{segmentLine(s)}</li>)}
                </ul>
                <Link to={`/show/${e.proposal.show_id}/book`} className="text-xs text-amber-300 underline">
                  Look it over in the card builder
                </Link>
              </div>
            )}
            {(e.drafts ?? []).map((d, j) => <AssistantDraftCard key={j} federationId={federationId} draft={d} />)}
            {e.lookups && e.lookups.length > 0 && (
              <details className="text-[10px] text-gray-400" data-testid="assistant-lookups">
                <summary>Looked up: {e.lookups.map(l => l.label).join(', ')}</summary>
                <ul className="mt-1 space-y-1 pl-3">
                  {e.lookups.map((l, j) => (
                    <li key={j}><span className="text-gray-300">{l.label}:</span> {l.lines.join(' ')}</li>
                  ))}
                </ul>
              </details>
            )}
            {e.written_by_ai && <p className="text-[10px] text-gray-500">Written by AI from your records.</p>}
          </li>
        ))}
      </ol>
      <div ref={bottom} />

      {entries.length === 0 && (
        <div className="flex flex-wrap gap-2">
          {STARTERS.map(s => (
            <button key={s} type="button" className={button} disabled={busy} onClick={() => ask(s)}>{s}</button>
          ))}
        </div>
      )}

      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      <form className="flex gap-2" onSubmit={e => { e.preventDefault(); void ask(question); }}>
        <input value={question} onChange={e => setQuestion(e.target.value)} maxLength={500} aria-label="Question for the assistant"
          placeholder="Ask the assistant" className="flex-1 bg-gray-900 border border-gray-700 rounded px-2 py-1 text-xs text-gray-100" />
        <button type="submit" className={button} disabled={busy || !question.trim()}>{busy ? 'Thinking…' : 'Ask'}</button>
      </form>
    </section>
  );
}
