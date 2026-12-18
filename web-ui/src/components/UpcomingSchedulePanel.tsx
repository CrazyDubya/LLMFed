import { useState } from 'react';
import { api, type CareerHubShow, type PlayerAction } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import PlayMatchPanel from './PlayMatchPanel';

function formatShowType(showType: string): string {
  switch (showType) {
    case 'ppv':
      return 'PPV';
    case 'house_show':
      return 'House';
    case 'special':
      return 'Special';
    default:
      return 'Weekly';
  }
}

export interface UpcomingSchedulePanelProps {
  worldId: string;
  wrestlerId: string;
  dayKey?: string | null;
  federationName?: string | null;
  shows: CareerHubShow[];
  isSigned: boolean;
  onActionSubmitted?: (action: PlayerAction, label: string) => void;
}

export default function UpcomingSchedulePanel({
  worldId,
  wrestlerId,
  dayKey,
  federationName,
  shows,
  isSigned,
  onActionSubmitted,
}: UpcomingSchedulePanelProps) {
  const [requesting, setRequesting] = useState(false);
  const [requestedDay, setRequestedDay] = useState<string | null | undefined>(null);
  const [error, setError] = useState('');

  const hasBookedShow = shows.some(show => show.is_booked);
  const sentToday = requestedDay !== null && requestedDay === dayKey;

  async function askForMatch() {
    if (requesting) return;
    setRequesting(true);
    setError('');
    try {
      const action = await api.submitAction(worldId, 'request_match', { wrestler_id: wrestlerId });
      setRequestedDay(dayKey);
      onActionSubmitted?.(action, 'Requesting a match');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setRequesting(false);
    }
  }

  return (
    <section
      aria-labelledby="upcoming-schedule-heading"
      className="bg-panel border border-line shadow-poster"
    >
      <div className="px-4 py-3 border-b border-line flex flex-wrap items-center justify-between gap-3">
        <h2
          id="upcoming-schedule-heading"
          className="font-display text-xl uppercase tracking-wide text-gray-100"
        >
          Upcoming Schedule
        </h2>
        {isSigned && !hasBookedShow && (
          <button
            type="button"
            disabled={requesting || sentToday}
            onClick={() => { void askForMatch(); }}
            className="px-3 py-1.5 bg-inset border border-amber-700 text-amber-400 hover:bg-accent hover:text-white disabled:opacity-50 text-xs font-semibold uppercase tracking-wider transition-colors"
          >
            {requesting ? 'Requesting...' : sentToday ? 'Match Requested' : 'Ask for a match'}
          </button>
        )}
      </div>

      {/* Inline match beat caller when booked */}
      <div className="px-4 empty:hidden">
        <PlayMatchPanel worldId={worldId} wrestlerId={wrestlerId} dayKey={dayKey} />
      </div>

      {shows.length === 0 ? (
        <div className="p-4 text-sm text-gray-400">
          {isSigned
            ? 'No upcoming federation shows scheduled yet.'
            : 'Sign with a federation to see upcoming show dates and request bookings.'}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-line bg-inset">
                <th className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-gray-400">Date</th>
                <th className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-gray-400">Show</th>
                <th className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-gray-400">Type</th>
                <th className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-gray-400 text-right">
                  Booking Status
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line tabular-nums">
              {shows.map(show => {
                const isPpv = show.show_type === 'ppv';
                return (
                  <tr key={show.id} className="hover:bg-surface/60 transition-colors">
                    <td className="px-4 py-2.5 text-sm text-gray-400 whitespace-nowrap">
                      {show.game_date}
                    </td>
                    <td className="px-4 py-2.5 text-sm font-medium text-gray-100">
                      <div>{show.name}</div>
                      {show.is_booked && show.opponents.length > 0 && (
                        <div className="text-xs text-amber-400 font-normal">
                          vs {show.opponents.join(', ')}
                        </div>
                      )}
                    </td>
                    <td className={`px-4 py-2.5 text-xs font-semibold uppercase tracking-wider ${isPpv ? 'text-amber-400' : 'text-gray-400'}`}>
                      {formatShowType(show.show_type)}
                    </td>
                    <td className="px-4 py-2.5 text-right whitespace-nowrap">
                      {show.is_booked ? (
                        <span className="inline-block px-2 py-0.5 bg-accent text-white text-[11px] font-semibold uppercase tracking-wider">
                          Booked
                        </span>
                      ) : (
                        <span className="inline-block px-2 py-0.5 bg-inset border border-line text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                          Unbooked
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {sentToday && (
        <div
          role="status"
          aria-live="polite"
          className="px-4 py-2 border-t border-line bg-inset text-xs text-amber-400"
        >
          Match request submitted{federationName ? ` to ${federationName} booking committee` : ''}.
        </div>
      )}
      {error && (
        <div
          role="alert"
          className="px-4 py-2 border-t border-line bg-inset text-xs text-red-400"
        >
          {error}
        </div>
      )}
    </section>
  );
}
