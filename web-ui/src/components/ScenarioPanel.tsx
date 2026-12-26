import { useEffect, useState } from 'react';
import { api, type ScenarioProgress } from '../api/client';
import { SectionHeading } from './ui';

interface ScenarioPanelProps {
  worldId: string;
  /** Changes when the day moves on, so progress is read again. */
  dayKey?: string | null;
}

function shown(p: ScenarioProgress): string {
  if (p.current === null) return '';
  if (p.kind === 'budget') return `$${Math.round(p.current).toLocaleString()} of $${Math.round(p.target).toLocaleString()}`;
  if (p.kind === 'prestige_rank') return `Ranked #${p.current}`;
  if (p.kind === 'fans_multiple') return `${Math.round(p.current).toLocaleString()} fans`;
  return `${Math.round(p.current)} of ${Math.round(p.target)}`;
}

/** The world's scenario goal: how close the host's promotion is and how long is left. */
export default function ScenarioPanel({ worldId, dayKey }: ScenarioPanelProps) {
  const [progress, setProgress] = useState<ScenarioProgress | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getWorldScenario(worldId, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        const found = data && typeof data === 'object' && !Array.isArray(data) ? data.scenario : null;
        setProgress(found && typeof found === 'object' && found.id ? found : null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setProgress(null);
      });
    return () => controller.abort();
  }, [worldId, dayKey]);

  if (!progress) return null;
  const pct = Math.round((progress.fraction || 0) * 100);
  const tone = progress.status === 'won' ? 'text-green-400' : progress.status === 'lost' ? 'text-red-400' : 'text-amber-400';

  return (
    <section className="bg-inset border border-gray-800 rounded-lg p-4" aria-labelledby="scenario-title">
      <div className="flex items-center justify-between mb-1">
        <SectionHeading as="h2" variant="panel" id="scenario-title" className="text-sm font-bold text-gray-200">{progress.title}</SectionHeading>
        <span className={`text-xs font-semibold ${tone}`}>
          {progress.status === 'active' ? `${progress.days_left} days left` : progress.status === 'won' ? 'Won' : 'Lost'}
        </span>
      </div>
      <p className="text-xs text-gray-400 mb-2">Goal: {progress.goal} by {progress.deadline}.</p>
      {progress.status === 'active' ? (
        <>
          <div className="h-2 rounded bg-gray-800 overflow-hidden" role="progressbar" aria-valuenow={pct}
            aria-valuemin={0} aria-valuemax={100} aria-label="Progress toward the goal">
            <div className="h-full bg-amber-500" style={{ width: `${pct}%` }} />
          </div>
          <p className="text-xs text-gray-400 mt-1">{shown(progress)}</p>
        </>
      ) : (
        <p className={`text-sm ${tone}`}>{progress.result}</p>
      )}
    </section>
  );
}
