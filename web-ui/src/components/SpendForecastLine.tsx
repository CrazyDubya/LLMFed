import { useEffect, useState } from 'react';
import { api, type SpendForecast } from '../api/client';
import { formatUsd } from '../utils/llm';

interface SpendForecastLineProps {
  worldId: string;
  /** Changes when the settings or spend change, so the estimate is read again. */
  refreshKey?: string;
}

/** About what the next advance will spend on the LLM, with a warning if it passes today's budget. */
export default function SpendForecastLine({ worldId, refreshKey }: SpendForecastLineProps) {
  const [view, setView] = useState<SpendForecast | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getSpendForecast(worldId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && typeof data.estimate_usd === 'number') setView(data); })
      .catch(() => { /* the panel works without the estimate */ });
    return () => controller.abort();
  }, [worldId, refreshKey]);

  if (!view || view.reason) return null;
  return (
    <div className="text-xs space-y-1" data-testid="spend-forecast">
      <p className="text-gray-400">
        Next advance: about {formatUsd(view.estimate_usd)} for {view.calls} {view.calls === 1 ? 'call' : 'calls'}
        {view.shows > 0 && ` (${view.shows} ${view.shows === 1 ? 'show' : 'shows'})`}
        {view.taped_calls > 0 && `, ${view.taped_calls} replayed free from the tape`}.
      </p>
      {view.warning && <p className="text-amber-400" role="status">{view.warning}</p>}
    </div>
  );
}
