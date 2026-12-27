import { useState } from 'react';
import type { EraRunView, EraWill } from '../api/client';
import { showYear } from '../utils/years';

type Mine = NonNullable<EraRunView['mine']>;
interface EraEstateFormProps {
  mine: Mine;
  busy: boolean;
  onSave: (body: { will: Partial<EraWill> | null; note: { text: string; about: string[] } | null }) => void;
  onHeir: (heir: string, sheet: unknown) => void;
}

const field = 'max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';
const button = 'rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const ABOUT: Record<string, string> = {
  money: 'Money', quality: 'Match quality', stars: 'Star power', prestige: 'Prestige', loyalty: 'The locker room', youth: 'Young talent',
  growth: 'Growth', tradition: 'Tradition',
};

/** Your will, which everyone hears, and your note, which only your heir will ever see. */
export default function EraEstateForm({ mine, busy, onSave, onHeir }: EraEstateFormProps) {
  const will = mine.will;
  const [heir, setHeir] = useState(will?.heir ?? '');
  const [shares, setShares] = useState<Record<string, number>>(
    Object.fromEntries(mine.heirs.map(h => [h.name, will && h.name !== will.heir ? Math.round((will.shares[h.name] ?? 0) * 100) : 0])));
  const [cut, setCut] = useState<string[]>(will?.cut ?? []);
  const [terms, setTerms] = useState<EraWill['terms']>(will?.terms ?? []);
  const [words, setWords] = useState(will?.words ?? '');
  const [note, setNote] = useState(mine.note?.text ?? '');
  const [about, setAbout] = useState(Object.keys(mine.note?.lean ?? {})[0] ?? '');
  const [sheetError, setSheetError] = useState('');

  const offers: EraWill['terms'] = [
    ...mine.titles.slice(0, 3).map(t => ({ kind: 'title', what: t.id, say: `The ${t.name} is never retired.` })),
    { kind: 'school', what: null, say: 'The school stays open.' },
    ...mine.enemies.filter(e => e.feeling < -20).slice(0, 2).map(e => ({ kind: 'enemy', what: e.id, say: `No deals with ${e.name}, ever.` })),
  ];
  const has = (t: EraWill['terms'][number]) => terms.some(x => x.kind === t.kind && x.what === t.what);

  const save = () => onSave({
    will: heir ? {
      heir, cut: cut.filter(c => c !== heir), terms, words,
      shares: Object.fromEntries(Object.entries(shares).filter(([who, part]) => who !== heir && !cut.includes(who) && part > 0).map(([who, part]) => [who, part / 100])),
    } : null,
    note: heir && note.trim() ? { text: note, about: about ? [about] : [] } : null,
  });

  const bring = async (who: string, file: File | undefined) => {
    if (!file) return;
    setSheetError('');
    try {
      onHeir(who, JSON.parse(await file.text()));
    } catch {
      setSheetError("That file isn't an heir sheet.");
    }
  };

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3 text-sm text-gray-200" aria-labelledby="estate-heading">
      <h3 id="estate-heading" className="font-semibold text-amber-300">Who follows you at {mine.name}</h3>
      <p>
        {mine.owner.name} is {mine.owner.age}. {will ? `Your will is written${will.written === 'by them' ? '' : ' for you'}.` : "If you don't write a will, one is written for you when the time comes, from your guidance."}
      </p>
      {mine.read && (
        <blockquote className="border-l-2 border-amber-600 pl-3" aria-label="The private note you were left">
          <p>{mine.read.text}</p>
          <footer className="text-xs text-gray-400">{mine.read.by}, {showYear(mine.read.year)}. {mine.read.why}</footer>
        </blockquote>
      )}
      {mine.heirs.length === 0 ? <p>There's nobody to leave it to yet. They come with the years.</p> : (
        <>
          <fieldset className="space-y-2">
            <legend className="text-xs text-gray-400">Your will. It's read out loud at the handover, so everyone will hear it.</legend>
            {mine.heirs.map(h => (
              <div key={h.name} className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2">
                  <input type="radio" name="heir" checked={heir === h.name} onChange={() => setHeir(h.name)} />
                  {h.name}, {h.relation}, {h.age}
                </label>
                {heir && heir !== h.name && (
                  <>
                    <label className="flex items-center gap-1 text-xs text-gray-400">
                      Share
                      <input type="number" min={0} max={90} className={`${field} w-16`} aria-label={`Share for ${h.name} in percent`} disabled={cut.includes(h.name)}
                        value={shares[h.name] ?? 0} onChange={e => setShares({ ...shares, [h.name]: Math.max(0, Math.min(90, Number(e.target.value) || 0)) })} />%
                    </label>
                    <label className="flex items-center gap-1 text-xs text-gray-400">
                      <input type="checkbox" aria-label={`Leave ${h.name} out`} checked={cut.includes(h.name)}
                        onChange={() => setCut(cut.includes(h.name) ? cut.filter(c => c !== h.name) : [...cut, h.name])} /> Left out
                    </label>
                  </>
                )}
                <label className="cursor-pointer text-xs text-gray-400 underline">
                  Bring a life for {h.name.split(' ')[0]}
                  <input type="file" accept="application/json,.json" className="sr-only" disabled={busy} onChange={e => { void bring(h.name, e.target.files?.[0]); e.target.value = ''; }} />
                </label>
                {h.life && <span className="text-xs text-gray-500">{h.life.events.length} events</span>}
              </div>
            ))}
            {sheetError && <p role="alert" className="text-xs text-red-400">{sheetError}</p>}
          </fieldset>
          {heir && (
            <>
              <fieldset className="space-y-1">
                <legend className="text-xs text-gray-400">What must be kept, up to three</legend>
                {offers.map(t => (
                  <label key={`${t.kind}-${t.what}`} className="flex items-center gap-2">
                    <input type="checkbox" checked={has(t)} disabled={!has(t) && terms.length >= 3}
                      onChange={() => setTerms(has(t) ? terms.filter(x => !(x.kind === t.kind && x.what === t.what)) : [...terms, t])} /> {t.say}
                  </label>
                ))}
              </fieldset>
              <label className="block text-xs text-gray-400">
                Last words, for everyone
                <textarea className={`${field} mt-1 block w-full`} rows={2} maxLength={2000} value={words} onChange={e => setWords(e.target.value)} />
              </label>
              <label className="block text-xs text-gray-400">
                A private note to {heir}. Nobody else ever sees it, or hears that there was one. They may follow it, misread it or defy it.
                <textarea className={`${field} mt-1 block w-full`} rows={3} maxLength={2000} value={note} onChange={e => setNote(e.target.value)} />
              </label>
              <label className="block text-xs text-gray-400">
                What the note is about
                <select className={`${field} mt-1 block`} value={about} onChange={e => setAbout(e.target.value)}>
                  <option value="">Something else</option>
                  {Object.entries(ABOUT).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </label>
            </>
          )}
          <button type="button" className={button} disabled={busy} onClick={save}>{heir ? 'Seal it' : 'Leave it to them'}</button>
        </>
      )}
    </section>
  );
}
