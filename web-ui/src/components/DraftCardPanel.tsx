import { useState } from 'react';
import { api, type CardDraft, type CardDraftBooking, type CardDraftSegment } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import DraftOrdersForm, { toDraftOrders, type DraftOrder } from './DraftOrdersForm';
import { matchFormatLabel } from '../utils/showSlots';

interface DraftCardPanelProps {
  showId: string;
  /** Who the promoter can give orders about. */
  roster?: { id: string; name: string }[];
  // Called with the booked card (the same shape as GET /shows/{id}/card).
  onBooked: (card: any) => void;
}

const ANGLE_KIND_LABELS: Record<string, string> = {
  backstage: 'Backstage confrontation',
  interview: 'Backstage interview',
  attack: 'Attack',
};

const SURPRISE_TYPE_LABELS: Record<string, string> = {
  debut: 'Secret debut',
  return: 'Secret return',
  legend: 'Legend, one night only',
};

function title(segment: CardDraftSegment): string {
  if (segment.kind === 'promo') return `Promo: ${segment.wrestler_name ?? 'A wrestler'}`;
  if (segment.kind === 'angle') {
    const lead = segment.wrestler_name ?? 'A wrestler';
    const target = segment.target_wrestler_name;
    if (segment.angle_kind === 'attack') return target ? `Attack: ${lead} attacks ${target}` : `Attack: ${lead}`;
    if (segment.angle_kind === 'backstage') return target ? `Backstage: ${lead} confronts ${target}` : `Backstage: ${lead}`;
    return target ? `Interview: ${lead} calls out ${target}` : `Interview: ${lead}`;
  }
  const names = (segment.participants ?? []).map(p => p.name);
  if ((segment.match_type === 'tag_team' || segment.match_type === 'mixed_tag') && names.length === 4) {
    return `${names[0]} & ${names[1]} vs ${names[2]} & ${names[3]}`;
  }
  if (segment.match_type === 'war_games' && names.length >= 6) {
    const half = names.length / 2;
    return `War Games: ${names.slice(0, half).join(' & ')} vs ${names.slice(half).join(' & ')}`;
  }
  return names.join(' vs ');
}

function details(segment: CardDraftSegment): string {
  if (segment.kind === 'promo') return '';
  if (segment.kind === 'angle') {
    const parts: string[] = [];
    if (segment.surprise) {
      parts.push(SURPRISE_TYPE_LABELS[segment.surprise_type ?? ''] ?? 'Surprise appearance');
    }
    const kindLabel = ANGLE_KIND_LABELS[segment.angle_kind ?? ''];
    if (kindLabel) parts.push(kindLabel);
    return parts.join(' · ');
  }
  const parts = [matchFormatLabel(segment.match_type ?? 'singles')];
  if (segment.championship_name) parts.push(segment.championship_name);
  if (segment.stipulation) parts.push(segment.stipulation);
  if (segment.planned_winner_name) parts.push(`Winner: ${segment.planned_winner_name}`);
  return parts.join(' · ');
}

function toBooking(segment: CardDraftSegment): CardDraftBooking {
  if (segment.kind === 'promo') return { kind: 'promo', wrestler_id: segment.wrestler_id };
  if (segment.kind === 'angle') {
    return {
      kind: 'angle',
      angle_kind: segment.angle_kind ?? 'interview',
      wrestler_id: segment.wrestler_id,
      target_wrestler_id: segment.target_wrestler_id ?? null,
      surprise: Boolean(segment.surprise),
    };
  }
  return {
    kind: 'match',
    participant_ids: (segment.participants ?? []).map(p => p.id),
    match_type: segment.match_type,
    stipulation: segment.stipulation,
    is_title_match: segment.is_title_match,
    championship_id: segment.championship_id,
    planned_winner_id: segment.planned_winner_id,
    planned_finish: segment.planned_finish,
    request_id: segment.request_id,
  };
}

export default function DraftCardPanel({ showId, roster = [], onBooked }: DraftCardPanelProps) {
  const [draft, setDraft] = useState<CardDraft | null>(null);
  const [rows, setRows] = useState<CardDraftSegment[]>([]);
  const [orders, setOrders] = useState<DraftOrder[]>([]);
  const [matches, setMatches] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const makeDraft = async () => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const result = await api.draftCard(showId, toDraftOrders(orders, matches));
      setDraft(result);
      setRows(result.segments ?? []);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const bookDraft = async () => {
    if (busy || rows.length === 0) return;
    setBusy(true);
    setError('');
    try {
      const card = await api.bookCardDraft(showId, rows.map(toBooking));
      setDraft(null);
      setRows([]);
      onBooked(card);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Draft my card" className="mt-3 bg-panel rounded border border-gray-800 p-4">
      {!draft ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-gray-400">Let the booker fill this card from your feuds, granted requests and pushes. Nothing is booked until you say so.</p>
          <button
            type="button"
            onClick={makeDraft}
            disabled={busy}
            className="px-3 py-1.5 rounded bg-amber-600 text-white text-sm font-medium disabled:opacity-50"
          >
            {busy ? 'Drafting…' : 'Draft my card'}
          </button>
          {roster.length > 1 && (
            <div className="w-full">
              <DraftOrdersForm roster={roster} orders={orders} matches={matches}
                onOrders={setOrders} onMatches={setMatches} />
            </div>
          )}
        </div>
      ) : (
        <div>
          <h3 className="font-semibold text-white">Drafted card{draft.builds_to ? `, building to ${draft.builds_to}` : ''}</h3>
          {rows.length === 0 ? (
            <p className="mt-2 text-sm text-gray-400">Nothing left on the draft.</p>
          ) : (
            <ol className="mt-2 space-y-2">
              {rows.map((segment, index) => {
                const name = title(segment);
                const more = details(segment);
                return (
                  <li key={`${index}-${name}`} className="rounded border border-gray-800 p-2 text-sm">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="text-white">{name}</p>
                        {more && <p className="text-gray-400">{more}</p>}
                        <p className="text-gray-500 italic">{segment.reason}</p>
                      </div>
                      <button
                        type="button"
                        onClick={() => setRows(current => current.filter((_, i) => i !== index))}
                        disabled={busy}
                        aria-label={`Drop ${name}`}
                        className="text-xs text-gray-400 hover:text-red-400 disabled:opacity-50"
                      >
                        Drop
                      </button>
                    </div>
                  </li>
                );
              })}
            </ol>
          )}
          {(draft.missed_orders ?? []).map(line => (
            <p key={line} className="mt-2 text-sm text-amber-300">{line}</p>
          ))}
          {(draft.notes ?? []).map(line => (
            <p key={line} className="mt-2 text-sm text-gray-300">{line}</p>
          ))}
          {draft.left_out.length > 0 && (
            <p className="mt-2 text-sm text-gray-400">
              Left off: {draft.left_out.map(w => `${w.name} (${w.why.toLowerCase()})`).join(', ')}
            </p>
          )}
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              onClick={bookDraft}
              disabled={busy || rows.length === 0}
              className="px-3 py-1.5 rounded bg-amber-600 text-white text-sm font-medium disabled:opacity-50"
            >
              {busy ? 'Booking…' : 'Book this card'}
            </button>
            <button
              type="button"
              onClick={() => { setDraft(null); setRows([]); setError(''); }}
              disabled={busy}
              className="px-3 py-1.5 rounded border border-gray-700 text-gray-300 text-sm disabled:opacity-50"
            >
              Discard
            </button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-red-400">{error}</p>}
    </section>
  );
}
