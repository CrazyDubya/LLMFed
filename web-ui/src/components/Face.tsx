import type { Portrait } from '../api/client';
import { lookOf, type Look } from '../utils/face';

function HairBack({ l }: { l: Look }) {
  const w = l.head;
  if (l.hair === 'long') return <path d={`M${50 - w - 4} 36 Q50 4 ${50 + w + 4} 36 L${50 + w + 6} 74 Q50 82 ${50 - w - 6} 74 Z`} fill={l.hairColor} />;
  if (l.hair === 'bob') return <path d={`M${50 - w - 4} 38 Q50 6 ${50 + w + 4} 38 L${50 + w + 4} 58 Q50 62 ${50 - w - 4} 58 Z`} fill={l.hairColor} />;
  if (l.hair === 'ponytail') return <path d={`M${50 + w - 4} 22 Q${50 + w + 18} 30 ${50 + w + 9} 66 Q${50 + w + 2} 50 ${50 + w - 2} 34 Z`} fill={l.hairColor} />;
  if (l.hair === 'braids') return <path d={`M${50 - w - 2} 36 L${50 - w - 7} 76 M${50 + w + 2} 36 L${50 + w + 7} 76`} stroke={l.hairColor} strokeWidth={6} strokeLinecap="round" strokeDasharray="5 3.4" />;
  if (l.hair === 'curly') return <g fill={l.hairColor}>{[-1, -0.6, -0.2, 0.2, 0.6, 1].map(k => <circle key={k} cx={50 + k * (w + 2)} cy={24 + Math.abs(k) * 12} r={8.5} />)}</g>;
  if (l.hair === 'bun') return <circle cx={50} cy={13} r={7.5} fill={l.hairColor} />;
  return null;
}

function HairFront({ l }: { l: Look }) {
  const w = l.head;
  const cap = (depth: number) => `M${50 - w - 0.5} 37 Q${50 - w} 15 50 15 Q${50 + w} 15 ${50 + w + 0.5} 37 Q${50 + w - 5} ${depth} 50 ${depth - 2} Q${50 - w + 5} ${depth} ${50 - w - 0.5} 37 Z`;
  if (l.hair === 'bald') return null;
  if (l.hair === 'mohawk') return <path d="M44 25 Q45 4 50 5 Q55 4 56 25 Q50 21 44 25 Z" fill={l.hairColor} />;
  if (l.hair === 'crew') return <path d={cap(25)} fill={l.hairColor} opacity={0.75} />;
  return <path d={cap(l.hair === 'bob' ? 31 : 27)} fill={l.hairColor} />;
}

function Beard({ l }: { l: Look }) {
  const w = l.head;
  const jaw = `M${50 - w + 0.5} 45 Q${50 - w + 1} 65 50 67.5 Q${50 + w - 1} 65 ${50 + w - 0.5} 45 Q${50 + w - 4} 53 50 52.5 Q${50 - w + 4} 53 ${50 - w + 0.5} 45 Z`;
  if (l.beard === 'full') return <path d={jaw} fill={l.hairColor} />;
  if (l.beard === 'stubble') return <path d={jaw} fill={l.hairColor} opacity={0.28} />;
  if (l.beard === 'goatee') return <path d="M44 53 Q50 50.5 56 53 L55 63 Q50 69 45 63 Z" fill={l.hairColor} />;
  if (l.beard === 'mustache') return <path d="M42 55 Q46 51 50 52.5 Q54 51 58 55 Q54 54.5 50 54.6 Q46 54.5 42 55 Z" fill={l.hairColor} />;
  return null;
}

function PaintOn({ l, clip }: { l: Look; clip: string }) {
  if (l.paint === 'none') return null;
  return (
    <g clipPath={`url(#${clip})`} fill={l.trim} opacity={0.88}>
      {l.paint === 'stripe' && <rect x={20} y={38} width={60} height={8} />}
      {l.paint === 'mask' && <path d="M20 30 H80 V44 Q64 51 50 44 Q36 51 20 44 Z" />}
      {l.paint === 'half' && <rect x={50} y={10} width={40} height={60} />}
      {l.paint === 'eyes' && <path d="M43 30 L46 50 L40 50 Z M57 30 L60 50 L54 50 Z" />}
      {l.paint === 'cheeks' && <path d="M34 48 l8 2 M34 52 l8 1.5 M66 48 l-8 2 M66 52 l-8 1.5" stroke={l.trim} strokeWidth={2} fill="none" />}
    </g>
  );
}

/** The drawing on its own, 100 by 100, to put inside another picture. */
export function FaceDrawing({ who }: { who: Portrait }) {
  const l = lookOf(who);
  const w = l.head, s = l.shoulders;
  const clip = `face-${who.seed}`;
  const brow = l.mood === 'heel' ? 2.2 : l.mood === 'face' ? -0.6 : 0.6;
  return (
    <g>
      <defs><clipPath id={clip}><path d={`M${50 - w} 40 Q${50 - w} 16 50 16 Q${50 + w} 16 ${50 + w} 40 Q${50 + w - 1} 66 50 67 Q${50 - w + 1} 66 ${50 - w} 40 Z`} /></clipPath></defs>
      <HairBack l={l} />
      <path d={`M${50 - s} 100 Q${50 - s} 80 ${50 - s * 0.62} 77 L43 72 V60 H57 V72 L${50 + s * 0.62} 77 Q${50 + s} 80 ${50 + s} 100 Z`} fill={l.shade} />
      <path d={`M${50 - s} 100 Q${50 - s} 81 ${50 - s * 0.6} 78.5 L43 74 Q50 79 57 74 L${50 + s * 0.6} 78.5 Q${50 + s} 81 ${50 + s} 100 Z`} fill={l.skin} />
      {l.strap === 0 && <path d={`M${50 - s * 0.62} 100 L${50 - s * 0.5} 79 L${50 - s * 0.3} 78 Q50 97 ${50 + s * 0.3} 78 L${50 + s * 0.5} 79 L${50 + s * 0.62} 100 Z`} fill={l.gear} stroke={l.trim} strokeWidth={1.2} />}
      {l.strap === 1 && <path d={`M${50 - s * 0.66} 100 L${50 + s * 0.34} 78 L${50 + s * 0.58} 79 L${50 + s * 0.66} 100 Z`} fill={l.gear} stroke={l.trim} strokeWidth={1.2} />}
      {l.strap === 2 && <path d={`M${50 - s * 0.94} 100 Q${50 - s} 84 ${50 - s * 0.6} 78 L${50 - s * 0.24} 77 L50 100 L${50 + s * 0.24} 77 L${50 + s * 0.6} 78 Q${50 + s} 84 ${50 + s * 0.94} 100 Z`} fill={l.gear} stroke={l.trim} strokeWidth={1.2} />}
      <ellipse cx={50 - w} cy={44} rx={2.6} ry={4.4} fill={l.shade} /><ellipse cx={50 + w} cy={44} rx={2.6} ry={4.4} fill={l.shade} />
      <path d={`M${50 - w} 40 Q${50 - w} 16 50 16 Q${50 + w} 16 ${50 + w} 40 Q${50 + w - 1} 66 50 67 Q${50 - w + 1} 66 ${50 - w} 40 Z`} fill={l.skin} />
      <PaintOn l={l} clip={clip} />
      <Beard l={l} />
      {[-1, 1].map(k => (
        <g key={k}>
          <ellipse cx={50 + k * 7} cy={41.5} rx={3.3} ry={l.mood === 'heel' ? 1.7 : 2.3} fill="#f7f4ee" />
          <circle cx={50 + k * 7} cy={41.6} r={1.6} fill={l.eyes} />
          <path d={`M${50 + k * 3} ${36.4 + brow} L${50 + k * 11} ${36.4 - brow * 0.6}`} stroke={l.hair === 'bald' && l.beard === 'none' ? '#3a2a20' : l.hairColor} strokeWidth={2} strokeLinecap="round" />
        </g>
      ))}
      <path d="M50 42 L48.4 49.4 Q50 50.6 51.8 49.4" fill="none" stroke={l.shade} strokeWidth={1.4} strokeLinecap="round" />
      <path d={l.mood === 'face' ? 'M45 56.5 Q50 60 55 56.5' : l.mood === 'heel' ? 'M45 58.4 Q51 57.4 55.5 55.6' : 'M45.5 57.4 H54.5'} fill="none" stroke={l.beard === 'full' || l.beard === 'goatee' ? '#e8c3b0' : '#7a3b30'} strokeWidth={1.7} strokeLinecap="round" />
      {l.lined && <path d="M45 30.5 Q50 29.5 55 30.5 M44.5 33.2 Q50 32 55.5 33.2" fill="none" stroke={l.shade} strokeWidth={0.9} />}
      <HairFront l={l} />
    </g>
  );
}

/** A wrestler's portrait, drawn from their name, build, age and which side they're on. */
export default function Face({ who, size = 40, className = '' }: { who: Portrait; size?: number; className?: string }) {
  return (
    <svg viewBox="0 0 100 100" width={size} height={size} role="img" aria-label={`Portrait of ${who.name}`}
      className={`shrink-0 rounded bg-gray-700 ${className}`}>
      <FaceDrawing who={who} />
    </svg>
  );
}
