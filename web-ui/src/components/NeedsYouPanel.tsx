import { useEffect, useState } from 'react';
import { api, type NeedsYou } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { TAB_LABELS, type TabKey } from '../pages/promoterScreens';
import { SectionHeading, Skeleton } from './ui';

interface NeedsYouPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the list is read again. */
  dayKey?: string | null;
  /** Opens one of the dashboard's screens. */
  onOpen: (tab: TabKey) => void;
}

function isNeedsYou(value: unknown): value is NeedsYou {
  const v = value as Partial<NeedsYou> | null;
  return !!v && Array.isArray(v.items) && typeof v.more === 'number';
}

function isTab(screen: string): screen is TabKey {
  return screen in TAB_LABELS;
}

/** Home's first panel: the decisions waiting on you today, each with the screen where you act on it. */
export default function NeedsYouPanel({ worldId, dayKey, onOpen }: NeedsYouPanelProps) {
  const [data, setData] = useState<NeedsYou | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getNeedsYou(worldId, controller.signal)
      .then(res => {
        if (!controller.signal.aborted) {
          if (isNeedsYou(res)) {
            setData(res);
            setError('');
          } else {
            setError('the server sent something unexpected');
          }
        }
      })
      .catch(err => { if (!controller.signal.aborted) setError(getErrorMessage(err)); });
    return () => controller.abort();
  }, [worldId, dayKey]);

  const count = data ? data.items.length + data.more : 0;

  return (
    <section aria-labelledby="needs-you-heading" className="mb-6 rounded-lg border border-gray-800 bg-panel p-4">
      <SectionHeading variant="display" id="needs-you-heading" className="text-lg text-white">
        What needs you{count > 0 && <span className="ml-2 text-base text-amber-400">{count}</span>}
      </SectionHeading>
      {error && <p role="alert" className="mt-2 text-sm text-red-400">Couldn't load what needs you: {error}</p>}
      {!data && !error && <Skeleton lines={3} className="mt-3" label="Loading what needs you" />}
      {data && data.items.length === 0 && (
        <p className="mt-2 text-sm text-gray-400">Nothing is waiting on you right now. Advance the day when you're ready.</p>
      )}
      {data && data.items.length > 0 && (
        <ul className="mt-3 divide-y divide-gray-800 border-t border-gray-800">
          {data.items.map((item, i) => (
            <li key={`${item.kind}-${i}`} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="text-sm text-gray-200">{item.text}</span>
              {isTab(item.screen) && (
                <button
                  type="button"
                  onClick={() => onOpen(item.screen as TabKey)}
                  className="rounded border border-gray-700 px-3 py-1 text-xs text-amber-300 hover:border-amber-500"
                >
                  Open {TAB_LABELS[item.screen as TabKey]}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {data && data.more > 0 && (
        <p className="mt-2 text-xs text-gray-500">And {data.more} more.</p>
      )}
    </section>
  );
}
