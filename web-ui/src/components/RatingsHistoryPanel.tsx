import { useEffect, useState } from 'react';
import { api, type RatingsHistory } from '../api/client';

const W = 560;
const H = 160;
const PAD = { left: 32, right: 12, top: 12, bottom: 22 };

/** TV ratings show by show, one line on one axis, with a dashed trend line and a table view. */
export default function RatingsHistoryPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [view, setView] = useState<RatingsHistory | null>(null);
  const [asTable, setAsTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getRatingsHistory(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.points)) setView(data); })
      .catch(() => { /* the business tab still works without the chart */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || view.points.length === 0) return null;
  const pts = view.points;
  const max = Math.max(1, ...pts.map(p => p.tv_rating));
  const top = Math.ceil(max);
  const x = (i: number) => PAD.left + (pts.length === 1 ? (W - PAD.left - PAD.right) / 2 : i * (W - PAD.left - PAD.right) / (pts.length - 1));
  const y = (v: number) => PAD.top + (1 - v / top) * (H - PAD.top - PAD.bottom);
  const line = pts.map((p, i) => `${x(i)},${y(p.tv_rating)}`).join(' ');
  const mean = pts.reduce((a, p) => a + p.tv_rating, 0) / pts.length;
  const trend = view.trend;
  const t0 = trend ? mean - trend.per_show * (pts.length - 1) / 2 : 0;
  const trendWords = trend
    ? `${trend.direction === 'flat' ? 'Flat' : trend.direction === 'rising' ? 'Rising' : 'Falling'}, ${trend.per_show >= 0 ? '+' : ''}${trend.per_show.toFixed(2)} a show`
    : 'Three rated shows are needed for a trend';
  const h = hover != null ? pts[hover] : null;

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="ratings-history-heading">
      <div className="flex items-center justify-between gap-2">
        <h3 id="ratings-history-heading" className="text-sm font-semibold text-amber-300">
          TV ratings <span className="font-normal text-gray-400" data-testid="ratings-trend">· {trendWords}</span>
        </h3>
        <button type="button" onClick={() => setAsTable(t => !t)} className="text-xs text-gray-400 underline hover:text-gray-200">
          {asTable ? 'Show as chart' : 'Show as table'}
        </button>
      </div>
      {asTable ? (
        <table className="w-full text-xs text-gray-300">
          <thead className="text-gray-500"><tr><th className="text-left">Date</th><th className="text-left">Show</th><th className="text-right">TV rating</th><th className="text-right">Stars</th><th className="text-right">Viewers</th></tr></thead>
          <tbody>
            {pts.map(p => (
              <tr key={p.show_id} data-testid="ratings-row">
                <td>{p.date}</td><td>{p.name}</td><td className="text-right">{p.tv_rating.toFixed(2)}</td>
                <td className="text-right">{p.rating != null ? p.rating.toFixed(2) : '–'}</td>
                <td className="text-right">{p.viewers != null ? p.viewers.toLocaleString() : '–'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`TV ratings for the last ${pts.length} shows. ${trendWords}.`}>
            {[0, top / 2, top].map(v => (
              <g key={v}>
                <line x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} stroke="currentColor" className="text-gray-800" strokeWidth={1} />
                <text x={PAD.left - 6} y={y(v) + 3} textAnchor="end" className="fill-gray-500" fontSize={10}>{v.toFixed(1)}</text>
              </g>
            ))}
            {trend && pts.length > 1 && (
              <line x1={x(0)} x2={x(pts.length - 1)} y1={y(t0)} y2={y(t0 + trend.per_show * (pts.length - 1))}
                stroke="currentColor" className="text-gray-500" strokeWidth={1.5} strokeDasharray="4 4" />
            )}
            <polyline points={line} fill="none" stroke="currentColor" className="text-amber-400" strokeWidth={2} strokeLinejoin="round" />
            {pts.map((p, i) => (
              <g key={p.show_id} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                <circle cx={x(i)} cy={y(p.tv_rating)} r={4} className="fill-amber-400" stroke="currentColor" strokeWidth={2} style={{ color: 'var(--surface-1, #111827)' }} />
                <circle cx={x(i)} cy={y(p.tv_rating)} r={12} fill="transparent" data-testid="ratings-point" />
              </g>
            ))}
            <text x={PAD.left} y={H - 6} className="fill-gray-500" fontSize={10}>{pts[0].date}</text>
            <text x={W - PAD.right} y={H - 6} textAnchor="end" className="fill-gray-500" fontSize={10}>{pts[pts.length - 1].date}</text>
          </svg>
          {h && (
            <div role="tooltip" className="pointer-events-none absolute left-2 top-2 rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200">
              {h.name}, {h.date}: TV {h.tv_rating.toFixed(2)}{h.rating != null ? `, ${h.rating.toFixed(2)} stars` : ''}{h.viewers != null ? `, ${h.viewers.toLocaleString()} viewers` : ''}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
