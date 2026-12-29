interface Cast { partners: string[]; against: string[] }

interface AngleGroupProps {
  roster: { id: string; name: string }[];
  lead: string;
  target: string;
  value: Cast;
  /** Six people are already in it. */
  full: boolean;
  onChange: (next: Cast) => void;
}

const SIDES = [['partners', 'With them'], ['against', 'On the other side']] as const;

/** Who stands with each side in a group angle. Six people in all, the two leads included. */
export default function AngleGroup({ roster, lead, target, value, full, onChange }: AngleGroupProps) {
  const inIt = new Set([lead, target, ...value.partners, ...value.against]);
  const name = (id: string) => roster.find(w => w.id === id)?.name ?? 'Someone';
  return (
    <div className="space-y-2">
      {SIDES.filter(([side]) => side === 'partners' || target).map(([side, label]) => (
        <div key={side}>
          <label htmlFor={`angle-${side}`} className="mb-1 block text-xs text-gray-400">{label}</label>
          <div className="flex flex-wrap items-center gap-2">
            {value[side].map(id => (
              <button key={id} type="button" aria-label={`Take out ${name(id)}`}
                onClick={() => onChange({ ...value, [side]: value[side].filter(x => x !== id) })}
                className="rounded border border-purple-700 px-2 py-0.5 text-xs text-purple-200 hover:border-purple-400">
                {name(id)} ×
              </button>
            ))}
            <select id={`angle-${side}`} value="" disabled={full}
              onChange={e => { if (e.target.value) onChange({ ...value, [side]: [...value[side], e.target.value] }); }}
              className="rounded border border-gray-700 bg-surface p-1 text-xs text-white disabled:opacity-50">
              <option value="">{full ? 'Six is the most' : 'Add someone...'}</option>
              {roster.filter(w => !inIt.has(w.id)).map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </div>
        </div>
      ))}
    </div>
  );
}
