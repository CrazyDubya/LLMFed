import { Link, useParams } from 'react-router-dom';
import FeudPlanList from '../components/FeudPlanList';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import { recordLine } from '../utils/feud';
import { getErrorMessage } from '../utils/errors';
import { backTarget } from '../utils/backTarget';
import { useGame } from '../context/GameContext';
import ProvenanceBadge from '../components/ProvenanceBadge';
import WrestlerLink from '../components/WrestlerLink';

const KIND_LABEL: Record<string, string> = {
  start: 'Start',
  promo: 'Promo',
  angle: 'Angle',
  turn: 'Turn',
  match: 'Match',
  end: 'End',
};

/** A feud told in order, with its "previously on" packages. */
export default function FeudPage() {
  const { storylineId } = useParams<{ storylineId: string }>();
  const back = backTarget(useGame().playerType);
  const { data: story, error, isLoading } = useQuery({
    queryKey: ['feud-story', storylineId],
    queryFn: ({ signal }) => api.getFeudStory(storylineId!, signal),
    enabled: !!storylineId,
  });

  if (isLoading) return <div className="min-h-screen bg-surface p-6 text-gray-400">Loading the feud…</div>;
  if (error || !story) {
    return (
      <div className="min-h-screen bg-surface p-6">
        <p role="alert" className="text-red-400 text-sm">{error ? getErrorMessage(error) : 'Feud not found.'}</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-surface">
      <div className="max-w-3xl mx-auto px-4 py-6 sm:px-6 space-y-4">
        <Link to={back.to} className="text-sm text-gray-400 hover:text-gray-200">{back.label}</Link>
        <header>
          <h1 className="text-2xl font-bold text-amber-400">{story.name}</h1>
          <p className="text-sm text-gray-400">
            {story.sides.map((side, i) => (
              <span key={side.wrestler_id}>
                {i > 0 && ' vs '}
                <WrestlerLink id={side.wrestler_id} name={side.name} className="text-gray-200" />
              </span>
            ))}
            {' · '}{story.status} · heat {story.heat}
          </p>
          <p className="text-sm text-gray-200 mt-1" data-testid="feud-record">{recordLine(story)}</p>
        </header>

        {story.plan && (
          <section aria-label="The plan" className="space-y-1">
            <h2 className="text-sm font-semibold text-gray-300">The plan: {story.plan.label.toLowerCase()}{story.plan.destination ? `, ending at ${story.plan.destination.name}` : ''}</h2>
            <FeudPlanList plan={story.plan} />
          </section>
        )}

        {story.packages.length > 0 && (
          <section aria-label="Previously on" className="space-y-2">
            {story.packages.map(pkg => (
              <blockquote key={pkg.show_id} className="border-l-2 border-amber-500 pl-3 text-sm text-gray-200">
                <div className="flex flex-wrap items-center gap-2 mb-1">
                  <p className="text-xs text-gray-400">Before {pkg.show_name} ({pkg.date})</p>
                  {(pkg.source === 'llm' || pkg.source === 'template') && (
                    <ProvenanceBadge source={pkg.source} />
                  )}
                </div>
                {pkg.text}
              </blockquote>
            ))}
          </section>
        )}

        {story.beats.length === 0 ? (
          <p className="text-sm text-gray-500">Nothing has happened in this feud yet.</p>
        ) : (
          <ol className="space-y-1" aria-label="What happened, in order">
            {story.beats.map((beat, i) => (
              <li key={`${beat.date}-${i}`} className="flex gap-3 border-b border-gray-800 py-1 text-sm">
                <span className="text-gray-500 text-xs font-mono w-20 shrink-0">{beat.date}</span>
                <span className="text-xs text-purple-300 w-12 shrink-0">{KIND_LABEL[beat.kind] ?? beat.kind}</span>
                <span className="text-gray-200">
                  {beat.match_id && beat.show_id ? <Link to={`/show/${beat.show_id}/page`} className="hover:underline">{beat.text}</Link>
                    : beat.text}
                  {beat.rating != null && <span className="text-xs text-gray-400"> · {beat.rating.toFixed(1)}★</span>}
                </span>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
