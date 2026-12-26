import { useState } from 'react';
import { type ContentPack, packFromFile, packSummary, STARTER } from '../utils/contentPack';
import { saveText } from '../utils/download';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500';

/** Load a content pack for a new world, or save a small one to start from. */
export default function ContentPackPicker({ value, onChange }: { value: ContentPack | null; onChange: (pack: ContentPack | null) => void }) {
  const [error, setError] = useState('');
  const load = async (file: File | undefined) => {
    if (!file) return;
    try {
      onChange(packFromFile(await file.text()));
      setError('');
    } catch (e) {
      onChange(null);
      setError(getErrorMessage(e));
    }
  };
  return (
    <div className="space-y-2 text-sm text-gray-300" role="group" aria-label="Content pack">
      {value ? (
        <p>
          Using {value.title}: {packSummary(value)}.{' '}
          <button type="button" className={button} onClick={() => onChange(null)}>Take it out</button>
        </p>
      ) : (
        <p className="text-xs text-gray-400">Fill the world with your own names, towns, buildings, networks, sponsors and celebrities.</p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <label className={`${button} cursor-pointer`}>
          Load a content pack
          <input type="file" accept=".json,application/json" className="sr-only"
            onChange={e => { void load(e.target.files?.[0]); e.target.value = ''; }} />
        </label>
        <button type="button" className={button} onClick={() => saveText(STARTER, 'content-pack.json', 'application/json')}>Save one to start from</button>
      </div>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </div>
  );
}
