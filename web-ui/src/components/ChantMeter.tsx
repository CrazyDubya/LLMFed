import { chantsFor, type ChantInput, type ChantLevel } from '../utils/chants';

const LEVEL_LABEL: Record<ChantLevel, string> = {
  quiet: 'Quiet crowd',
  warm: 'Warm crowd',
  hot: 'Hot crowd',
  electric: 'Electric crowd',
};

const LEVEL_BAR: Record<ChantLevel, string> = {
  quiet: 'bg-gray-500',
  warm: 'bg-yellow-500',
  hot: 'bg-orange-500',
  electric: 'bg-red-500',
};

export default function ChantMeter(props: ChantInput) {
  const { level, meter, chants } = chantsFor(props);
  return (
    <section aria-label="Chant meter" className="mt-3 rounded border border-gray-800 bg-[#0f0f14]/60 px-3 py-2">
      <div className="flex items-center gap-3 text-xs text-gray-400">
        <span className="w-28 shrink-0 font-medium text-gray-300">{LEVEL_LABEL[level]}</span>
        <div
          role="meter"
          aria-label="Crowd noise"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={meter}
          className="h-2 flex-1 overflow-hidden rounded bg-gray-800"
        >
          <div className={`h-full ${LEVEL_BAR[level]}`} style={{ width: `${meter}%` }} />
        </div>
      </div>
      {chants.length > 0 && (
        <ul aria-label="Crowd chants" className="mt-2 flex flex-wrap gap-2">
          {chants.map(chant => (
            <li key={chant} className="rounded bg-gray-800 px-2 py-0.5 text-xs italic text-gray-200">“{chant}”</li>
          ))}
        </ul>
      )}
    </section>
  );
}
