import { useId, useMemo, useState } from 'react';
import {
  api,
  type CareerHubPromoEvent,
  type CareerHubStoryline,
  type PlayerAction,
} from '../api/client';
import { getErrorMessage } from '../utils/errors';
import PromoBattlePanel from './PromoBattlePanel';

type PromoMode = 'solo' | 'battle';

export interface PromoStudioPanelProps {
  worldId: string;
  wrestlerId: string;
  wrestlerName: string;
  dayKey?: string | null;
  storylines: CareerHubStoryline[];
  recentPromos: CareerHubPromoEvent[];
  onActionSubmitted?: (action: PlayerAction, label: string) => void;
}

export default function PromoStudioPanel({
  worldId,
  wrestlerId,
  wrestlerName,
  dayKey,
  storylines,
  recentPromos,
  onActionSubmitted,
}: PromoStudioPanelProps) {
  const [mode, setMode] = useState<PromoMode>('solo');
  const [targetRivalId, setTargetRivalId] = useState<string>('');
  const [direction, setDirection] = useState<string>('');
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [error, setError] = useState('');
  const id = useId();

  // Deduplicated list of active storyline rivals for the solo promo dropdown
  const rivals = useMemo(() => {
    const seen = new Map<string, string>();
    for (const sl of storylines) {
      for (const r of sl.rivals) {
        if (!seen.has(r.id)) seen.set(r.id, r.name);
      }
    }
    return Array.from(seen, ([rid, name]) => ({ id: rid, name }));
  }, [storylines]);

  async function cutSoloPromo() {
    if (submitting) return;
    setSubmitting(true);
    setError('');
    setFeedback('');
    try {
      const payload: Record<string, unknown> = {
        wrestler_id: wrestlerId,
        direction: direction.trim(),
      };
      if (targetRivalId) {
        payload.target_wrestler_id = targetRivalId;
      }
      const action = await api.submitAction(worldId, 'cut_promo', payload);
      setDirection('');
      setFeedback('Solo promo queued. Outcomes will appear when the day advances.');
      onActionSubmitted?.(action, 'Cutting a solo promo');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  const latestPromo = recentPromos[0] ?? null;

  return (
    <section
      aria-labelledby="promo-studio-heading"
      className="bg-panel border border-line shadow-poster"
    >
      <div className="px-4 py-3 border-b border-line flex flex-wrap items-center justify-between gap-3">
        <h2
          id="promo-studio-heading"
          className="font-display text-xl uppercase tracking-wide text-gray-100"
        >
          Promo Studio
        </h2>

        <div
          role="tablist"
          aria-label="Promo Mode"
          className="flex items-center border border-line"
        >
          <button
            id={`${id}-tab-solo`}
            type="button"
            role="tab"
            aria-selected={mode === 'solo'}
            aria-controls={`${id}-panel-solo`}
            onClick={() => setMode('solo')}
            className={`px-3.5 py-1.5 text-xs font-semibold uppercase tracking-wider transition-colors ${
              mode === 'solo'
                ? 'bg-accent text-white'
                : 'bg-inset text-gray-400 hover:text-gray-100'
            }`}
          >
            Solo Promo
          </button>
          <button
            id={`${id}-tab-battle`}
            type="button"
            role="tab"
            aria-selected={mode === 'battle'}
            aria-controls={`${id}-panel-battle`}
            onClick={() => setMode('battle')}
            className={`px-3.5 py-1.5 border-l border-line text-xs font-semibold uppercase tracking-wider transition-colors ${
              mode === 'battle'
                ? 'bg-accent text-white'
                : 'bg-inset text-gray-400 hover:text-gray-100'
            }`}
          >
            Promo Battle
          </button>
        </div>
      </div>

      {mode === 'solo' ? (
        <div
          id={`${id}-panel-solo`}
          role="tabpanel"
          aria-labelledby={`${id}-tab-solo`}
          className="p-4 space-y-4"
        >
          <div className="grid grid-cols-1 md:grid-cols-12 gap-4">
            <div className="md:col-span-4">
              <label
                htmlFor={`${id}-target-rival`}
                className="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1.5"
              >
                Target Rival (optional)
              </label>
              <select
                id={`${id}-target-rival`}
                value={targetRivalId}
                onChange={e => setTargetRivalId(e.target.value)}
                className="w-full bg-inset border border-line text-gray-100 text-sm px-3 py-2 focus:border-amber-500 focus:outline-none"
              >
                <option value="">None (General Crowd Promo)</option>
                {rivals.map(r => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                  </option>
                ))}
              </select>
            </div>
            <div className="md:col-span-8">
              <label
                htmlFor={`${id}-promo-direction`}
                className="block text-xs font-semibold uppercase tracking-wider text-gray-400 mb-1.5"
              >
                Promo Direction
              </label>
              <input
                id={`${id}-promo-direction`}
                type="text"
                value={direction}
                onChange={e => setDirection(e.target.value)}
                placeholder="Promise to steal the show at the next PPV"
                className="w-full bg-inset border border-line text-gray-100 text-sm px-3 py-2 focus:border-amber-500 focus:outline-none placeholder:text-gray-500"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-4 pt-1">
            <button
              type="button"
              disabled={submitting}
              onClick={() => { void cutSoloPromo(); }}
              className="px-4 py-2 bg-accent hover:bg-accent-hover disabled:bg-gray-700 disabled:text-gray-400 text-white text-xs font-semibold uppercase tracking-wider transition-colors shadow-poster-sm"
            >
              {submitting ? 'Submitting...' : 'Cut Solo Promo'}
            </button>

            {latestPromo && (
              <div className="bg-inset border border-line px-3 py-2 text-xs text-gray-400 tabular-nums">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-100 mr-2">
                  Recent Promo
                </span>
                <span>{latestPromo.game_date}</span>
                <span className="mx-1.5">·</span>
                <span className="text-amber-400">{latestPromo.description}</span>
              </div>
            )}
          </div>

          {feedback && (
            <p role="status" aria-live="polite" className="text-xs text-green-400">
              {feedback}
            </p>
          )}
          {error && (
            <p role="alert" className="text-xs text-red-400">
              {error}
            </p>
          )}

          {recentPromos.length > 1 && (
            <div className="border-t border-line pt-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-400 mb-2">
                Recent Promo Outcomes
              </h3>
              <ul className="space-y-1.5 text-xs text-gray-300 tabular-nums">
                {recentPromos.slice(0, 5).map(ev => (
                  <li key={ev.id} className="flex flex-wrap gap-2">
                    <span className="text-gray-500 shrink-0">{ev.game_date}</span>
                    <span>{ev.description}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ) : (
        <div
          id={`${id}-panel-battle`}
          role="tabpanel"
          aria-labelledby={`${id}-tab-battle`}
          className="p-4"
        >
          <PromoBattlePanel
            worldId={worldId}
            speakers={[{ id: wrestlerId, name: wrestlerName }]}
            dayKey={dayKey}
            embedded
          />
        </div>
      )}
    </section>
  );
}
