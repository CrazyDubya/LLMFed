import { useEffect, useState } from 'react';
import { RING, ringFrames, type Figure, type Pose, type RingPerson, type RingSpot } from '../utils/ringView';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const GEAR = ['#e0a030', '#4c9be8', '#d8574b', '#5bb974', '#a97be0', '#e079b0', '#4cc0b8', '#c8c4b8', '#e8803c', '#8aa0f0'];
const SPEEDS = [{ label: 'Slow', ms: 2400 }, { label: 'Normal', ms: 1300 }, { label: 'Fast', ms: 550 }];

/** Arms and legs for each pose, drawn from the hips at 0,0 with the head up. A figure lying down is the same one, tipped over. */
const LIMBS: Record<Pose, string> = {
  stand: 'M0 -26 L-10 -14 M0 -26 L10 -14 M0 0 L-7 20 M0 0 L7 20',
  hit: 'M0 -26 L20 -28 M0 -26 L-9 -13 M0 0 L-9 19 M0 0 L10 19',
  down: 'M0 -26 L-13 -20 M0 -26 L13 -20 M0 0 L-8 19 M0 0 L8 19',
  fly: 'M0 -26 L16 -38 M0 -26 L-12 -38 M0 0 L-15 12 M0 0 L-12 20',
  hold: 'M0 -26 L15 -17 M0 -26 L15 -23 M0 0 L-10 14 L-4 20 M0 0 L9 19',
  pin: 'M0 -26 L16 -10 M0 -26 L-4 -8 M0 0 L-13 7 M0 0 L-16 13',
  win: 'M0 -26 L10 -48 M0 -26 L-10 -14 M0 0 L-7 20 M0 0 L7 20',
  apron: 'M0 -26 L-9 -16 M0 -26 L9 -16 M0 0 L-4 20 M0 0 L4 20',
};
const TILT: Partial<Record<Pose, number>> = { down: 88, fly: 58, pin: 52, hold: 14, hit: 8 };

function Wrestler({ figure, name, color, still }: { figure: Figure; name: string; color: string; still: boolean }) {
  const { x, y, pose, facing } = figure;
  const small = pose === 'apron' ? 0.8 : 1.15;
  const drop = pose === 'down' ? 16 : pose === 'pin' ? 8 : 0;  // lying down puts the hips on the mat
  const move = still ? undefined : 'transform 450ms ease';
  return (
    <g style={{ transform: `translate(${x}px, ${y}px)`, transition: move }}>
      <ellipse cx={0} cy={24} rx={18} ry={5} fill="#000" opacity={0.35} />
      <g style={{ transform: `translate(0px, ${drop}px) scale(${facing * small}, ${small}) rotate(${TILT[pose] ?? 0}deg)`, transition: move }}>
        <path d={LIMBS[pose]} stroke={color} strokeWidth={6} strokeLinecap="round" strokeLinejoin="round" fill="none" />
        <path d="M0 -28 L0 0" stroke={color} strokeWidth={13} strokeLinecap="round" />
        <circle cx={0} cy={-41} r={8} fill="#d9b48f" />
      </g>
      {pose === 'apron' && <text y={40} textAnchor="middle" fontSize={11} className="fill-gray-300">{name.length > 12 ? `${name.slice(0, 11)}…` : name}</text>}
    </g>
  );
}

/** Watch a match on a drawn ring: figures move, hit, fly and pin from the play-by-play, at the speed you like. */
export default function RingView({ spots, people }: { spots: RingSpot[]; people: RingPerson[] }) {
  const [at, setAt] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [still] = useState(() => typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const frames = ringFrames(spots, people);
  const last = frames.length - 1;
  const running = playing && at < last;

  useEffect(() => {
    if (!running) return;
    const timer = setTimeout(() => setAt(n => n + 1), SPEEDS[speed].ms);
    return () => clearTimeout(timer);
  }, [running, at, speed]);

  if (people.length < 2 || spots.length === 0) return null;
  const frame = frames[Math.min(at, last)];
  const { left, right, top, bottom } = RING;
  const colorOf = (id: string) => GEAR[people.findIndex(p => p.id === id) % GEAR.length];

  return (
    <section aria-label="Ring view" className="mt-2 space-y-2 rounded border border-gray-800 bg-surface/60 p-2">
      <svg viewBox="0 0 500 310" className="h-auto w-full max-w-xl mx-auto" role="img" aria-label={frame.caption}>
        <path d={`M${left - 10} ${bottom + 18} L${right + 10} ${bottom + 18} L${right + 10} ${bottom + 44} L${left - 10} ${bottom + 44} Z`} fill="#5c2018" />
        <path d={`M${left + 26} ${top - 12} L${right - 26} ${top - 12} L${right + 10} ${bottom + 18} L${left - 10} ${bottom + 18} Z`}
          fill={frame.big ? '#efe3c4' : '#cfc6b2'} style={still ? undefined : { transition: 'fill 300ms' }} />
        {[0, 1, 2].map(i => (
          <path key={i} d={`M${left - 10} ${bottom - 2 - i * 16} L${left + 26} ${top - 26 - i * 13} L${right - 26} ${top - 26 - i * 13} L${right + 10} ${bottom - 2 - i * 16}`}
            fill="none" stroke={['#b5452a', '#e8e0d0', '#b5452a'][i]} strokeWidth={2.5} />
        ))}
        {[[left - 10, bottom + 18, 58], [right + 10, bottom + 18, 58], [left + 26, top - 12, 44], [right - 26, top - 12, 44]].map(([x, y, h], i) => (
          <rect key={i} x={x - 4} y={y - h} width={8} height={h} rx={2} fill="#8a8272" />
        ))}
        {/* always in the same order: a figure that changes place in the drawing would jump instead of sliding */}
        {[...frame.figures].sort((a, b) => a.id < b.id ? -1 : 1).map(f => (
          <Wrestler key={f.id} figure={f} name={people.find(p => p.id === f.id)?.name ?? ''} color={colorOf(f.id)} still={still} />
        ))}
      </svg>
      <ul className="flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs text-gray-300">
        {people.map(p => (
          <li key={p.id} className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-2.5 w-2.5 rounded-full" style={{ backgroundColor: colorOf(p.id) }} />{p.name}
          </li>
        ))}
      </ul>
      <p className={`min-h-10 text-center text-sm ${frame.big ? 'font-semibold text-amber-300' : 'text-gray-300'}`} aria-live={running ? 'off' : 'polite'}>{frame.caption}</p>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <button type="button" className={button} disabled={at === 0} onClick={() => { setPlaying(false); setAt(at - 1); }} aria-label="Back one move">Back</button>
        <button type="button" className={button} onClick={() => { if (at >= last) setAt(0); setPlaying(!running); }}>
          {running ? 'Pause' : at >= last ? 'Watch again' : 'Play'}
        </button>
        <button type="button" className={button} disabled={at >= last} onClick={() => { setPlaying(false); setAt(at + 1); }} aria-label="On one move">Next</button>
        <select aria-label="Speed" value={speed} onChange={e => setSpeed(Number(e.target.value))}
          className="rounded border border-gray-700 bg-surface px-1 py-1 text-xs text-gray-200">
          {SPEEDS.map((s, i) => <option key={s.label} value={i}>{s.label}</option>)}
        </select>
        <input type="range" min={0} max={last} value={at} aria-label="Where in the match" className="w-40"
          onChange={e => { setPlaying(false); setAt(Number(e.target.value)); }} />
      </div>
    </section>
  );
}
