import { useEffect, useRef, useState } from 'react';
import { api, type LockerCulture } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface LockerCulturePanelProps {
  federationId: string;
}

/** How the promotion runs its locker room, and what each choice costs and buys. */
export default function LockerCulturePanel({ federationId }: LockerCulturePanelProps) {
  const [view, setView] = useState<LockerCulture | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const inFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getLockerCulture(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.options)) setView(data); })
      .catch(() => { /* the roster works without this */ });
    return () => controller.abort();
  }, [federationId]);

  if (!view) return null;
  const current = view.options.find(o => o.key === view.culture);

  async function choose(culture: string) {
    if (inFlight.current) return;
    inFlight.current = true;
    setSaving(true);
    setError('');
    try {
      setView(await api.setLockerCulture(federationId, culture));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  }

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="culture-heading">
      <h3 id="culture-heading" className="text-sm font-semibold text-amber-300">Locker room culture</h3>
      <label className="block text-sm text-gray-300 space-y-1">
        <span>How the back is run</span>
        <select className="w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100"
          value={view.culture} disabled={saving} onChange={e => void choose(e.target.value)}>
          {view.options.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
        </select>
      </label>
      {current && <p className="text-xs text-gray-400" data-testid="culture-blurb">{current.blurb}</p>}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
