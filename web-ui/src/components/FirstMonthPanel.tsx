import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type FirstMonthView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { isFirstMonthView, screenTab } from '../utils/firstMonth';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';
import { TAB_LABELS, type TabKey } from '../pages/promoterScreens';

interface FirstMonthPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the path is read again. */
  dayKey?: string | null;
  /** Opens one of the dashboard's screens. */
  onOpen: (tab: TabKey) => void;
}

const button = 'px-2 py-0.5 rounded border border-gray-700 text-[11px] text-gray-200 hover:border-amber-500 disabled:opacity-40';

/** A new promoter's first month: a coach line, five goals, and nudges as parts of the game start to matter. */
export default function FirstMonthPanel({ worldId, dayKey, onOpen }: FirstMonthPanelProps) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['first-month', worldId, dayKey ?? null] as const;
  const { data: view = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getFirstMonth(worldId, signal);
      return isFirstMonthView(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!view || view.status !== 'active') return null;

  const dismiss = async () => {
    setBusy(true);
    setError('');
    try {
      const data = await api.dismissFirstMonth(worldId);
      queryClient.setQueryData<FirstMonthView | null>(queryKey, isFirstMonthView(data) ? data : null);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const goals = view.goals ?? [];
  const done = goals.filter(g => g.done).length;
  const coachTab = screenTab(view.coach?.screen);
  const others = (view.nudges ?? []).filter(n => n.text !== view.coach?.text);

  return (
    <section className="bg-panel rounded-lg p-4 border border-amber-700/50 space-y-3" aria-labelledby="first-month-heading">
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 id="first-month-heading" className="text-sm font-semibold text-amber-300">Your first month</h3>
          <p className="text-xs text-gray-500">Day {view.day} of {view.days} · {done} of {goals.length} goals done</p>
        </div>
        <button type="button" className={button} disabled={busy} onClick={dismiss}>Hide this</button>
      </div>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {view.coach && (
        <div className="flex flex-wrap items-center gap-2" role="status">
          <p className="text-sm text-gray-100">{view.coach.text}</p>
          {coachTab && (
            <button type="button" className={button} onClick={() => onOpen(coachTab)}>
              Go to {TAB_LABELS[coachTab]}
            </button>
          )}
        </div>
      )}

      <ul className="grid gap-1 sm:grid-cols-2" aria-label="First month goals">
        {goals.map(g => {
          const tab = screenTab(g.screen);
          return (
            <li key={g.key} className="flex items-center gap-2 text-xs">
              <span aria-hidden="true" className={g.done ? 'text-green-400' : 'text-gray-500'}>{g.done ? '✓' : '○'}</span>
              {tab && !g.done ? (
                <button type="button" className="text-gray-200 underline decoration-gray-600 hover:text-amber-300"
                  onClick={() => onOpen(tab)}>{g.label}</button>
              ) : (
                <span className={g.done ? 'text-gray-500 line-through' : 'text-gray-200'}>
                  {g.label}{g.done && <span className="sr-only"> (done)</span>}
                </span>
              )}
            </li>
          );
        })}
      </ul>

      {others.length > 0 && (
        <ul className="space-y-1" aria-label="Worth a look">
          {others.map(n => {
            const tab = screenTab(n.screen);
            return (
              <li key={n.key} className="text-xs text-gray-300">
                {n.text}
                {tab && (
                  <button type="button" className={`${button} ml-2`} onClick={() => onOpen(tab)}>Open</button>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {view.scenario && (
        <p className="text-[11px] text-gray-500">
          Your scenario goal still counts: {view.scenario.goal} by {view.scenario.deadline}.
        </p>
      )}
    </section>
  );
}
