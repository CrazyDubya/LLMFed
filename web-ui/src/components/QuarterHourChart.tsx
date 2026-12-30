import type { QuarterHourPoint } from '../api/client';
import { SectionHeading } from './ui';

const MARK_LABEL = { gained_most: 'Gained most', lost_most: 'Lost most' } as const;

function millions(viewers: number) {
  return `${(viewers / 1_000_000).toFixed(2)}M`;
}

function signed(delta: number) {
  const abs = Math.abs(delta);
  const text = abs >= 1000 ? `${Math.round(abs / 1000).toLocaleString()}K` : abs.toLocaleString();
  return `${delta >= 0 ? '+' : '-'}${text}`;
}

/** Viewers by segment: one bar per segment, with the biggest gain and loss marked. */
export default function QuarterHourChart({ points }: { points: QuarterHourPoint[] }) {
  if (points.length === 0) return null;
  const top = Math.max(...points.map(p => p.viewers));
  const low = Math.min(...points.map(p => p.viewers));
  const floor = Math.max(0, low - (top - low || top * 0.1));
  return (
    <section aria-label="Viewers by segment" className="mt-6 text-left">
      <SectionHeading as="h3" variant="panel" className="text-sm font-semibold text-gray-300 mb-3">Viewers by segment</SectionHeading>
      <ol className="space-y-2">
        {points.map(point => {
          const width = top > floor ? 15 + 85 * (point.viewers - floor) / (top - floor) : 100;
          const up = point.delta >= 0;
          return (
            <li key={point.segment_id} data-testid="quarter-hour" className="text-xs">
              <div className="flex justify-between gap-3 text-gray-400">
                <span className="truncate">
                  <span className="font-mono text-gray-500">{point.minute}′ </span>{point.label}
                  {point.mark && (
                    <span className={`ml-2 rounded px-1.5 py-0.5 ${
                      point.mark === 'gained_most' ? 'bg-green-900/60 text-green-300' : 'bg-red-900/60 text-red-300'
                    }`}>{MARK_LABEL[point.mark]}</span>
                  )}
                </span>
                <span className="shrink-0">
                  {millions(point.viewers)}{' '}
                  <span className={up ? 'text-green-400' : 'text-red-400'}>{signed(point.delta)}</span>
                </span>
              </div>
              <div className="mt-1 h-2 rounded bg-gray-800">
                <div className={`h-2 rounded ${up ? 'bg-blue-500' : 'bg-red-500/80'}`} style={{ width: `${width}%` }} />
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
