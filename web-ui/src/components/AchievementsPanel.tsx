import { useEffect, useState } from 'react';
import { api, type Achievements } from '../api/client';
import { SectionHeading } from './ui';

interface AchievementsPanelProps {
  federationId: string;
  /** Changes when the day moves on, so new achievements show up. */
  dayKey?: string | null;
}

/** Milestones the promotion has reached, read from its real results, with progress toward the rest. */
export default function AchievementsPanel({ federationId, dayKey }: AchievementsPanelProps) {
  const [view, setView] = useState<Achievements | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getAchievements(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.achievements)) setView(data); })
      .catch(() => { /* achievements are a nicety; a failed read shows nothing */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || !view.has_achievements) return null;
  const earned = view.achievements.filter(a => a.earned);
  const rest = view.achievements.filter(a => !a.earned);
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="achievements-heading">
      <div className="flex items-center justify-between gap-2">
        <SectionHeading id="achievements-heading" className="text-sm font-semibold text-amber-300">
          Achievements <span className="text-gray-400 font-normal">({view.earned} of {view.total})</span>
        </SectionHeading>
        <button type="button" onClick={() => setOpen(o => !o)} aria-expanded={open}
          className="text-xs text-gray-400 hover:text-gray-200 underline">
          {open ? 'Hide the rest' : 'Show what is left'}
        </button>
      </div>
      {earned.length === 0 ? <p className="text-xs text-gray-500">Nothing yet. Run your first show.</p> : (
        <ul className="flex flex-wrap gap-2" aria-label="Earned">
          {earned.map(a => (
            <li key={a.key} title={a.how} data-testid="achievement-earned"
              className="rounded border border-amber-700 bg-amber-900/20 px-2 py-0.5 text-xs text-amber-200">
              {a.name}{a.earned_on ? ` · ${a.earned_on}` : ''}
            </li>
          ))}
        </ul>
      )}
      {open && (
        <ul className="space-y-0.5 text-xs text-gray-400" aria-label="Still to earn">
          {rest.map(a => (
            <li key={a.key} data-testid="achievement-open">
              <span className="text-gray-300">{a.name}</span>: {a.how}
              {a.progress ? ` (${a.progress[0]} of ${a.progress[1]})` : ''}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
