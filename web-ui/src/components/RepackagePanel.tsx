import { useState } from 'react';
import { api } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const ARCHETYPES = ['monster_heel', 'underdog_face', 'cocky_technician', 'silent_assassin', 'cult_leader',
  'comedy_act', 'anti_hero', 'legacy', 'patriot', 'daredevil'];
const words = (key: string) => key.replace(/_/g, ' ');

interface Props {
  federationId: string;
  roster: { id: string; name: string; alignment: string }[];
  onDone: () => void;
}

/** Give a signed wrestler a new name and character. Popularity drifts toward the middle; their next match gives a pop. */
export default function RepackagePanel({ federationId, roster, onDone }: Props) {
  const [wrestlerId, setWrestlerId] = useState('');
  const [name, setName] = useState('');
  const [alignment, setAlignment] = useState('heel');
  const [archetype, setArchetype] = useState('');
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');

  if (roster.length === 0) return null;
  const submit = async () => {
    if (!wrestlerId) return;
    setBusy(true);
    setNote('');
    try {
      const r = await api.repackageWrestler(federationId, wrestlerId, {
        alignment, ...(name.trim() ? { name: name.trim() } : {}), ...(archetype ? { archetype } : {}),
      });
      setNote(`${r.old_name === r.name ? r.name : `${r.old_name} is now ${r.name}`}, a ${words(r.archetype)} (${r.alignment}). `
        + `Popularity ${r.popularity_before} to ${r.popularity}; their next match gives a fresh-start pop.`);
      setName('');
      onDone();
    } catch (err) {
      setNote(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="repackage-heading">
      <h3 id="repackage-heading" className="text-sm font-semibold text-amber-300">Repackage a wrestler</h3>
      <div className="flex flex-wrap items-end gap-2 text-xs text-gray-400">
        <label className="flex flex-col gap-1">Wrestler
          <select value={wrestlerId} onChange={e => setWrestlerId(e.target.value)} className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100">
            <option value="">Pick one</option>
            {roster.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">New ring name
          <input value={name} onChange={e => setName(e.target.value)} placeholder="Keep the same" maxLength={60}
            className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100" />
        </label>
        <label className="flex flex-col gap-1">Alignment
          <select value={alignment} onChange={e => setAlignment(e.target.value)} className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100">
            <option value="face">Face</option><option value="heel">Heel</option><option value="tweener">Tweener</option>
          </select>
        </label>
        <label className="flex flex-col gap-1">Character
          <select value={archetype} onChange={e => setArchetype(e.target.value)} className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100">
            <option value="">Let the game pick</option>
            {ARCHETYPES.map(a => <option key={a} value={a}>{words(a)}</option>)}
          </select>
        </label>
        <button type="button" onClick={submit} disabled={busy || !wrestlerId}
          className="rounded bg-amber-600 px-3 py-1.5 text-xs font-semibold text-black hover:bg-amber-500 disabled:opacity-50">
          {busy ? 'Repackaging…' : 'Repackage'}
        </button>
      </div>
      {note && <p role="status" className="text-xs text-gray-300">{note}</p>}
    </section>
  );
}
