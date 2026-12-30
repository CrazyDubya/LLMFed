import { useEffect, useId, useState } from 'react';
import { api, type ChampionshipReign } from '../../api/client';
import { getErrorMessage } from '../../utils/errors';

interface Props {
  championshipId: string;
  titleName: string;
  refreshKey: string;
  defaultOpen?: boolean;
}

interface ReignWithReasons extends ChampionshipReign {
  how_won?: string | null;
  how_lost?: string | null;
}

function formatReason(reason: string) {
  return reason.replaceAll('_', ' ').replace(/^./, first => first.toUpperCase());
}

function reignHolderText(reign: ReignWithReasons): { primary: string; secondary: string | null } {
  const names = [reign.wrestler_name ?? 'Unknown'];
  if (reign.wrestler2_id || reign.wrestler2_name) {
    names.push(reign.wrestler2_name ?? 'Unknown');
  }
  const pair = names.join(' & ');
  if (reign.tag_team_name) {
    return { primary: reign.tag_team_name, secondary: pair };
  }
  return { primary: pair, secondary: null };
}

export default function ReignHistory({ championshipId, titleName, refreshKey, defaultOpen = false }: Props) {
  const panelId = useId();
  const [open, setOpen] = useState(defaultOpen);
  const [reigns, setReigns] = useState<ReignWithReasons[] | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    api.getChampionshipHistory(championshipId, controller.signal)
      .then(history => {
        setReigns(history);
        setError('');
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(getErrorMessage(err));
      });
    return () => controller.abort();
  }, [open, championshipId, refreshKey, attempt]);

  return (
    <div className={defaultOpen ? '' : 'mt-3'}>
      {!defaultOpen && (
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen(!open)}
          className="text-xs font-medium text-amber-300 hover:text-amber-200"
        >
          {open ? 'Hide reign history' : 'Show reign history'}
        </button>
      )}
      {open && (
        <div id={panelId} className={defaultOpen ? '' : 'mt-3 border-t border-gray-800 pt-3'}>
          {error && (
            <div role="alert" className="mb-2 flex items-center gap-3 text-sm text-red-400">
              <span>{error}</span>
              <button
                type="button"
                onClick={() => {
                  setError('');
                  setAttempt(attempt + 1);
                }}
                className="px-2 py-0.5 bg-gray-700 hover:bg-gray-600 text-white rounded text-xs"
              >Retry</button>
            </div>
          )}
          {reigns === null ? (
            !error && <p className="text-sm text-gray-500">Loading reign history...</p>
          ) : reigns.length === 0 ? (
            <p className="text-sm text-gray-500">No reigns recorded yet.</p>
          ) : (
            <ol aria-label={`${titleName} reign history`} className="space-y-2">
              {reigns.map(reign => {
                const holder = reignHolderText(reign);
                return (
                  <li key={reign.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-sm">
                    <span className="flex flex-col">
                      <span className="flex items-center gap-2">
                        <span className="font-medium text-gray-100">{holder.primary}</span>
                        {reign.reign_end === null && (
                          <span className="px-2 py-0.5 rounded text-xs bg-amber-900/50 text-amber-300">Current</span>
                        )}
                      </span>
                      {holder.secondary && (
                        <span className="text-xs text-gray-400">{holder.secondary}</span>
                      )}
                    </span>
                    <span className="text-gray-400">
                      {reign.reign_start} – {reign.reign_end ?? 'present'}
                      {' | '}
                      {reign.defenses} {reign.defenses === 1 ? 'defense' : 'defenses'}
                    </span>
                    {(reign.how_won || reign.how_lost) && (
                      <div className="flex basis-full flex-wrap gap-x-3 gap-y-1 text-xs text-gray-400">
                        {reign.how_won && <span>Won by: {formatReason(reign.how_won)}</span>}
                        {reign.how_lost && <span>Ended by: {formatReason(reign.how_lost)}</span>}
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
          )}
        </div>
      )}
    </div>
  );
}
