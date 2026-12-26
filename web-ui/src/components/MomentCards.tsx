import { useRef, useState } from 'react';
import type { ShowMoment } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { POSTER_COLORS as c, savePicture } from '../utils/poster';

const FONT = "Impact, 'Haettenschweiler', 'Arial Narrow Bold', 'Arial Narrow', sans-serif";
const BODY = "Georgia, 'Times New Roman', serif";
const SIZE = { width: 500, height: 700 };
const fit = (text: string, max: number) => text.length > max ? `${text.slice(0, max - 1)}…` : text;

/** Up to three lines of a name, broken between words. */
function wrap(text: string, width: number): string[] {
  const lines: string[] = [];
  for (const word of text.split(/\s+/)) {
    const last = lines[lines.length - 1];
    if (last && `${last} ${word}`.length <= width) lines[lines.length - 1] = `${last} ${word}`;
    else lines.push(word);
  }
  return lines.length > 3 ? [...lines.slice(0, 2), fit(lines.slice(2).join(' '), width)] : lines;
}

export function PictureCard({ moment, show, federation, date }: { moment: ShowMoment; show: string; federation: string | null; date: string }) {
  const ref = useRef<SVGSVGElement>(null);
  const [error, setError] = useState('');
  const { width, height } = SIZE;
  const mid = width / 2;
  const lines = wrap(moment.headline.toUpperCase(), 13);
  const top = 330 - (lines.length - 1) * 34;
  const save = async () => {
    try {
      if (ref.current) await savePicture(ref.current, `${moment.headline.toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${date}.png`);
    } catch (e) {
      setError(getErrorMessage(e));
    }
  };
  return (
    <div className="space-y-1">
      <svg ref={ref} xmlns="http://www.w3.org/2000/svg" viewBox={`0 0 ${width} ${height}`} role="img"
        aria-label={`${moment.badge}: ${moment.headline}, ${moment.line}`} className="h-auto w-full rounded">
        <rect width={width} height={height} fill={c.cream} />
        <rect x={16} y={16} width={width - 32} height={height - 32} fill={c.ink} />
        <rect x={16} y={56} width={width - 32} height={64} fill={c.rust} />
        <text x={mid} y={101} textAnchor="middle" fill={c.cream} fontFamily={FONT} fontSize={36} letterSpacing={4}>
          {fit(moment.badge.toUpperCase(), 20)}
        </text>
        {/* a ring post and three ropes, so the card reads as wrestling without a picture */}
        {[190, 206, 222].map(y => <line key={y} x1={40} x2={width - 40} y1={y} y2={y} stroke={c.muted} strokeWidth={3} />)}
        <rect x={mid - 9} y={174} width={18} height={64} fill={c.rust} />
        {lines.map((line, i) => (
          <text key={i} x={mid} y={top + i * 68} textAnchor="middle" fill={c.cream} fontFamily={FONT} fontSize={62}
            textLength={line.length > 12 ? width - 90 : undefined} lengthAdjust="spacingAndGlyphs">{line}</text>
        ))}
        <text x={mid} y={490} textAnchor="middle" fill={c.cream} fontFamily={BODY} fontSize={26}>{fit(moment.line, 34)}</text>
        {moment.stars != null && (
          <text x={mid} y={545} textAnchor="middle" fill={c.rust} fontFamily={FONT} fontSize={40}>
            {'★'.repeat(Math.round(moment.stars))} {moment.stars.toFixed(1)}
          </text>
        )}
        <text x={mid} y={620} textAnchor="middle" fill={c.muted} fontFamily={BODY} fontSize={22}>{fit(show, 36)}</text>
        <text x={mid} y={652} textAnchor="middle" fill={c.muted} fontFamily={BODY} fontSize={20}>{[federation, date].filter(Boolean).join(', ')}</text>
      </svg>
      <button type="button" onClick={() => void save()} aria-label={`Save the ${moment.headline} card`}
        className="text-xs text-amber-400 hover:text-amber-300">Save picture</button>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </div>
  );
}

/** The night's moments as cards to save and share: new champions, classics, debuts. */
export default function MomentCards({ moments, show, federation, date }: {
  moments: ShowMoment[]; show: string; federation: string | null; date: string;
}) {
  return (
    <section aria-labelledby="moment-cards" className="space-y-2">
      <h2 id="moment-cards" className="heading-display text-sm font-semibold text-gray-200">Moments from the night</h2>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {moments.map(m => <li key={m.key}><PictureCard moment={m} show={show} federation={federation} date={date} /></li>)}
      </ul>
    </section>
  );
}
