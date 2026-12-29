import { useState } from 'react';
import { api, type CardForecast, type ForecastRange } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface ForecastPanelProps {
  showId: string;
  /** Changes whenever the card changes, so an older forecast is marked out of date. */
  cardKey: string;
  /** Applies a suggested running order. Without it the suggestion is shown with no button. */
  onApplyOrder?: (segmentOrder: string[]) => Promise<void>;
}

const money = (n: number) => `$${Math.round(n).toLocaleString('en-US')}`;
const count = (n: number) => Math.round(n).toLocaleString('en-US');
const stars = (n: number) => n.toFixed(1);

export function rangeText(r: ForecastRange, fmt: (n: number) => string): string {
  return r.low === r.high ? fmt(r.mid) : `${fmt(r.mid)} (${fmt(r.low)} to ${fmt(r.high)})`;
}

/** What the card is likely to do: each match's stars, the show rating, the house and the money. */
export default function ForecastPanel({ showId, cardKey, onApplyOrder }: ForecastPanelProps) {
  const [forecast, setForecast] = useState<CardForecast | null>(null);
  const [forKey, setForKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState('');

  const apply = async (order: string[]) => {
    if (!onApplyOrder) return;
    setApplying(true);
    setError('');
    try {
      await onApplyOrder(order);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setApplying(false);
    }
  };

  const run = async () => {
    setBusy(true);
    setError('');
    try {
      setForecast(await api.getShowForecast(showId));
      setForKey(cardKey);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const stale = forecast !== null && forKey !== cardKey;
  const m = forecast?.money;
  return (
    <section className="mt-3 bg-panel rounded border border-gray-800 p-3 space-y-2" aria-labelledby="forecast-heading">
      <div className="flex items-center justify-between gap-2">
        <h3 id="forecast-heading" className="text-sm font-semibold text-amber-300">Forecast</h3>
        <button type="button" onClick={run} disabled={busy}
          className="px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40">
          {busy ? 'Forecasting…' : forecast ? 'Forecast again' : 'Forecast this card'}
        </button>
      </div>
      {error && <p className="text-xs text-red-400" role="alert">{error}</p>}
      {stale && <p className="text-xs text-amber-400" data-testid="forecast-stale">The card changed since this forecast.</p>}
      {forecast && (
        <>
          <ul className="space-y-1 text-sm">
            {forecast.matches.map(match => (
              <li key={match.segment_id} data-testid="forecast-match" className="flex flex-wrap gap-x-2">
                <span className="text-gray-200">{match.wrestlers.join(' vs ')}</span>
                {match.decider && <span className="text-xs text-amber-300" data-testid="forecast-decider">decider: one win each</span>}
                {match.rating ? (
                  <span className="text-gray-400">{rangeText(match.rating, stars)} stars</span>
                ) : <span className="text-gray-500">{match.reason}</span>}
                {match.planned_winner ? <span className="text-xs text-gray-500">planned: {match.planned_winner}</span>
                  : match.likely_winner && match.likely_winner_share != null && (
                    <span className="text-xs text-gray-500">
                      {match.likely_winner} wins {Math.round(match.likely_winner_share * 100)}% of runs
                    </span>
                  )}
              </li>
            ))}
          </ul>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
            {forecast.show_rating && (<><dt className="text-gray-400">Show rating</dt>
              <dd data-testid="forecast-show-rating">{rangeText(forecast.show_rating, stars)} stars</dd></>)}
            {m?.attendance && m.capacity && (<><dt className="text-gray-400">Attendance</dt>
              <dd>{rangeText(m.attendance, count)} of {count(m.capacity)}</dd></>)}
            {m?.gate && (<><dt className="text-gray-400">Gate</dt><dd>{rangeText(m.gate, money)}</dd></>)}
            {m?.ppv_buys && (<><dt className="text-gray-400">PPV buys</dt><dd>{rangeText(m.ppv_buys, count)}</dd></>)}
            {m?.event_prestige && (<><dt className="text-gray-400">Event prestige</dt>
              <dd data-testid="forecast-event-prestige">
                {m.event_prestige.prestige} from {m.event_prestige.editions} past edition{m.event_prestige.editions === 1 ? '' : 's'}
                {' '}({m.event_prestige.buys_multiplier >= 1 ? '+' : ''}{Math.round((m.event_prestige.buys_multiplier - 1) * 100)}% buys)
              </dd></>)}
            {m?.tv_rating && (<><dt className="text-gray-400">TV rating</dt>
              <dd>{rangeText(m.tv_rating, n => n.toFixed(2))}</dd></>)}
            {m?.revenue && (<><dt className="text-gray-400">Takings after venue</dt>
              <dd data-testid="forecast-revenue">{rangeText(m.revenue, money)}</dd></>)}
          </dl>
          {forecast.balance && forecast.balance.length > 0 && (
            <ul className="border-t border-gray-800 pt-2 space-y-1 text-sm text-amber-300" data-testid="card-balance">
              {forecast.balance.map(w => <li key={w.kind}>{w.message}</li>)}
            </ul>
          )}
          {forecast.running_order?.changed && !stale && (
            <div className="border-t border-gray-800 pt-2 space-y-1" data-testid="running-order">
              <p className="text-xs text-gray-400">
                Suggested running order, main event kept last (card flow bonus {forecast.running_order.flow_bonus_now.toFixed(1)}
                {' '}to {forecast.running_order.flow_bonus_after.toFixed(1)}):
              </p>
              <ol className="list-decimal list-inside text-sm text-gray-200">
                {forecast.running_order.matches.map((name, i) => <li key={`${i}-${name}`}>{name}</li>)}
              </ol>
              {onApplyOrder && (
                <button type="button" disabled={applying} onClick={() => apply(forecast.running_order!.segment_order)}
                  className="px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40">
                  {applying ? 'Reordering…' : 'Use this order'}
                </button>
              )}
            </div>
          )}
          <p className="text-xs text-gray-500">{forecast.note}</p>
        </>
      )}
    </section>
  );
}
