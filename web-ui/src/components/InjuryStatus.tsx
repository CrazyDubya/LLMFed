import { useState } from 'react';
import { api, type Injury } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface Hurt {
  id: string; name: string; is_injured: boolean;
  injury_return_date?: string | null; injury?: Injury | null;
}

/** "moderate knee", or just "injured" for an injury from before they had detail. */
export function injuryLabel(injury?: Injury | null): string {
  const words = [injury?.severity, injury?.body_part].filter(Boolean).join(' ');
  return words || 'injured';
}

/**
 * A roster row's status, and the promoter's call on an injury:
 * rest them, rush them back at a risk, or write them off TV with someone to blame.
 */
export default function InjuryStatus({ federationId, wrestler, roster, onChanged, onError }: {
  federationId: string | null;
  wrestler: Hurt;
  roster: { id: string; name: string }[];
  onChanged: () => void;
  onError?: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [blaming, setBlaming] = useState(false);
  const [blamed, setBlamed] = useState('');
  const injury = wrestler.injury;
  const rushed = injury?.plan === 'rush' && !wrestler.is_injured;

  const decide = async (plan: 'rest' | 'rush' | 'write_off', blamedId?: string) => {
    if (!federationId) return;
    setBusy(true);
    try {
      await api.setInjuryPlan(federationId, wrestler.id, plan, blamedId);
      setBlaming(false);
      onChanged();
    } catch (err) {
      onError?.(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (rushed) {
    return (
      <div className="text-xs space-y-1">
        <span className="text-yellow-400">Working hurt ({injuryLabel(injury)})</span>
        {injury?.heals_on && <div className="text-gray-500">Heals {injury.heals_on}</div>}
        <button disabled={busy} onClick={() => decide('rest')} className="text-gray-300 underline disabled:opacity-50">
          Rest
        </button>
      </div>
    );
  }
  if (!wrestler.is_injured) return <span className="text-green-400 text-xs">Active</span>;
  if (injury?.plan === 'time_off' || injury?.plan === 'suspended') {
    return (
      <div className="text-xs space-y-1">
        <span className="text-sky-300">{injury.plan === 'suspended' ? 'Suspended' : 'On time off'}</span>
        {wrestler.injury_return_date && <div className="text-gray-500">Back {wrestler.injury_return_date}</div>}
      </div>
    );
  }

  const writtenOff = injury?.plan === 'written_off';
  const others = roster.filter(w => w.id !== wrestler.id);
  return (
    <div className="text-xs space-y-1">
      <span className="text-red-400">INJURED: {injuryLabel(injury)}</span>
      {wrestler.injury_return_date && <div className="text-gray-500">Back {wrestler.injury_return_date}</div>}
      {writtenOff ? (
        <div className="text-gray-400">Written off TV</div>
      ) : blaming ? (
        <div className="flex flex-wrap items-center justify-center gap-1">
          <label className="sr-only" htmlFor={`blame-${wrestler.id}`}>Who takes the blame</label>
          <select id={`blame-${wrestler.id}`} value={blamed} onChange={e => setBlamed(e.target.value)}
                  className="bg-gray-900 border border-gray-700 rounded px-1 py-0.5 text-gray-200">
            <option value="">Nobody</option>
            {others.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
          <button disabled={busy} onClick={() => decide('write_off', blamed || undefined)}
                  className="text-amber-300 underline disabled:opacity-50">Write off</button>
          <button onClick={() => setBlaming(false)} className="text-gray-500 underline">Cancel</button>
        </div>
      ) : (
        <div className="flex flex-wrap justify-center gap-2">
          <button disabled={busy} onClick={() => decide('rush')} className="text-yellow-300 underline disabled:opacity-50">
            Rush back
          </button>
          <button disabled={busy} onClick={() => setBlaming(true)} className="text-amber-300 underline disabled:opacity-50">
            Write off TV
          </button>
        </div>
      )}
    </div>
  );
}
