import { useEffect, useState } from 'react';
import { api, type KayfabePolicy } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface KayfabePanelProps {
  federationId: string;
}

const field = 'w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';

/** How strictly the promotion's people stay in character: the office, the promos and what they post. */
export default function KayfabePanel({ federationId }: KayfabePanelProps) {
  const [view, setView] = useState<KayfabePolicy | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getKayfabe(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.levels)) setView(data); })
      .catch(() => { /* the roster works without this */ });
    return () => controller.abort();
  }, [federationId]);

  if (!view) return null;
  const level = view.levels.find(o => o.key === view.strictness);
  const social = view.social_options.find(o => o.key === view.social);

  async function change(next: Parameters<typeof api.setKayfabe>[1]) {
    setSaving(true);
    setError('');
    try {
      setView(await api.setKayfabe(federationId, next));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="kayfabe-heading">
      <h3 id="kayfabe-heading" className="text-sm font-semibold text-amber-300">Staying in character</h3>
      <label className="block text-sm text-gray-300 space-y-1">
        <span>How strict the office is</span>
        <select className={field} value={view.strictness} disabled={saving}
          onChange={e => void change({ strictness: e.target.value })}>
          {view.levels.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
        </select>
      </label>
      {level && <p className="text-xs text-gray-400" data-testid="kayfabe-level">{level.blurb}</p>}
      <label className="block text-sm text-gray-300 space-y-1">
        <span>What they may post</span>
        <select className={field} value={view.social} disabled={saving}
          onChange={e => void change({ social: e.target.value })}>
          {view.social_options.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}
        </select>
      </label>
      {social && <p className="text-xs text-gray-400" data-testid="kayfabe-social">{social.blurb}</p>}
      <label className="flex items-center gap-2 text-sm text-gray-300">
        <input type="checkbox" checked={view.worked_shoots} disabled={saving}
          onChange={e => void change({ worked_shoots: e.target.checked })} />
        Promos may blur what&apos;s real and what isn&apos;t
      </label>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
