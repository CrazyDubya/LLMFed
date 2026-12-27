import { useEffect, useState } from 'react';
import { api, type PromoterPersona } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const field = 'w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';

/** The kind of promoter you are, which changes how rivals, wrestlers and the press take what you say. */
export default function PersonaPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [view, setView] = useState<PromoterPersona | null>(null);
  const [style, setStyle] = useState('');
  const [name, setName] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const show = (data: PromoterPersona) => {
    setView(data);
    setStyle(data.style ?? '');
    setName(data.name);
  };

  useEffect(() => {
    const controller = new AbortController();
    api.getPersona(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.options)) show(data); })
      .catch(() => { /* the world tab works without this */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view) return null;
  const picked = view.options.find(o => o.key === style);

  const save = async () => {
    setSaving(true);
    setError('');
    try {
      show(await api.setPersona(federationId, style, name));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3" aria-labelledby="persona-heading">
      <div>
        <h3 id="persona-heading" className="text-sm font-semibold text-amber-300">What kind of promoter are you?</h3>
        <p className="text-xs text-gray-400">
          A reputation everyone knows. {view.can_change_from ? `Yours can change from ${view.can_change_from}.` : 'Once picked, it lasts at least 90 days.'}
        </p>
      </div>
      <fieldset className="grid gap-2 sm:grid-cols-2" disabled={saving}>
        <legend className="sr-only">Persona</legend>
        {view.options.map(o => (
          <label key={o.key} className="flex items-start gap-2 text-sm text-gray-200">
            <input type="radio" name="persona" className="mt-1" checked={style === o.key} onChange={() => setStyle(o.key)}
              disabled={!!view.can_change_from && o.key !== view.style} />
            <span>{o.label} <span className="block text-xs text-gray-500">{o.blurb}</span></span>
          </label>
        ))}
      </fieldset>
      {picked && (
        <ul className="space-y-1 text-xs text-gray-300">
          <li><span className="text-gray-500">Rivals:</span> {picked.rivals}</li>
          <li><span className="text-gray-500">Wrestlers:</span> {picked.wrestlers}</li>
          <li><span className="text-gray-500">Press:</span> {picked.press}</li>
          {view.style === style && view.like_minded.length > 0 && <li><span className="text-gray-500">Runs things like you:</span> {view.like_minded.join(', ')}</li>}
        </ul>
      )}
      <label className="block text-sm text-gray-300 space-y-1">
        <span>What the press calls you (optional)</span>
        <input className={field} value={name} maxLength={40} disabled={saving} onChange={e => setName(e.target.value)} />
      </label>
      <button type="button" className="rounded bg-amber-600 px-3 py-1 text-sm text-white disabled:bg-gray-700"
        disabled={saving || !style || (style === view.style && name === view.name)} onClick={() => void save()}>Save</button>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
