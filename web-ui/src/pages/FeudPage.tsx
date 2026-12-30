import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type StorylineUpdateRequest } from '../api/client';
import FeudPlanList from '../components/FeudPlanList';
import { recordLine } from '../utils/feud';
import { getErrorMessage } from '../utils/errors';
import { backTarget } from '../utils/backTarget';
import { formatStorylineType } from '../utils/storylines';
import { useGame } from '../context/GameContext';
import ProvenanceBadge from '../components/ProvenanceBadge';
import WrestlerLink from '../components/WrestlerLink';
import StorylineEditForm from '../components/StorylineEditForm';
import StorylineResolveForm from '../components/StorylineResolveForm';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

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
  const { playerType, federationId } = useGame();
  const [searchParams] = useSearchParams();
  const back = backTarget(playerType, searchParams.get('watch'));
  const queryClient = useQueryClient();

  const [editing, setEditing] = useState(false);
  const [resolving, setResolving] = useState(false);
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState('');

  const { data: story, error, isLoading } = useQuery({
    queryKey: ['feud-story', storylineId],
    queryFn: ({ signal }) => api.getFeudStory(storylineId!, signal),
    enabled: !!storylineId,
  });
  useDocumentTitle(story?.name, 'Feud');

  const canEdit =
    playerType === 'promoter' &&
    Boolean(story) &&
    (story!.can_edit !== undefined
      ? story!.can_edit
      : Boolean(federationId && story!.federation_id === federationId));

  const rosterFedId = story?.federation_id || federationId;
  const { data: roster = [] } = useQuery({
    queryKey: ['federation-roster', rosterFedId],
    queryFn: () => api.getRoster(rosterFedId!),
    enabled: editing && canEdit && Boolean(rosterFedId),
  });

  const mutateStoryline = async (payload: StorylineUpdateRequest) => {
    if (!storylineId) return;
    setSaving(true);
    setActionError('');
    try {
      await api.advanceStoryline(storylineId, payload);
      setEditing(false);
      setResolving(false);
      await queryClient.invalidateQueries({ queryKey: ['feud-story', storylineId] });
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  if (isLoading) return <PageShell mainClassName="p-6 text-gray-400">Loading the feud…</PageShell>;
  if (error || !story) {
    return (
      <PageShell mainClassName="p-6">
        <p role="alert" className="text-red-400 text-sm">{error ? getErrorMessage(error) : 'Feud not found.'}</p>
      </PageShell>
    );
  }

  const participants = story.participants && story.participants.length > 0
    ? story.participants
    : story.sides.map((s, idx) => ({
      wrestler_id: s.wrestler_id,
      wrestler_name: s.name,
      role: idx === 0 ? 'protagonist' : idx === 1 ? 'antagonist' : 'ally',
    }));

  return (
    <PageShell>
      <div className="max-w-3xl mx-auto px-4 py-6 sm:px-6 space-y-4">
        <Link to={back.to} className="text-sm text-gray-400 hover:text-gray-200">{back.label}</Link>
        <header>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-amber-400">{story.name}</h1>
            <span className="px-2 py-0.5 rounded text-xs bg-gray-800 text-gray-300">
              {formatStorylineType(story.storyline_type)}
            </span>
          </div>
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
          {story.description && (
            <p className="text-sm text-gray-300 mt-2">{story.description}</p>
          )}
          {story.status !== 'resolved' && story.planned_blowoff && (
            <p className="text-xs text-gray-400 mt-1">Planned blowoff: {story.planned_blowoff}</p>
          )}
          {story.status === 'resolved' && (story.resolution || story.end_date) && (
            <p className="text-sm text-amber-300 mt-2" data-testid="feud-resolution">
              Ended{story.end_date ? ` ${story.end_date}` : ''}: {story.resolution || 'Resolved'}
            </p>
          )}
        </header>

        {canEdit && story.status !== 'resolved' && (
          <section aria-label="Promoter storyline controls" className="rounded-lg border border-gray-800 bg-panel p-3">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={saving}
                onClick={() => mutateStoryline({ heat_boost: 10 })}
                className="px-2.5 py-1 text-xs bg-amber-800 hover:bg-amber-700 disabled:bg-gray-700 text-amber-100 rounded"
              >+Heat</button>
              {story.status === 'brewing' && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => mutateStoryline({ status: 'active' })}
                  className="px-2.5 py-1 text-xs bg-green-800 hover:bg-green-700 disabled:bg-gray-700 text-green-100 rounded"
                >Activate</button>
              )}
              {story.status === 'active' && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => mutateStoryline({ status: 'climax' })}
                  className="px-2.5 py-1 text-xs bg-red-800 hover:bg-red-700 disabled:bg-gray-700 text-red-100 rounded"
                >Climax</button>
              )}
              <button
                type="button"
                disabled={saving}
                onClick={() => {
                  setEditing(false);
                  setResolving(prev => !prev);
                }}
                className="px-2.5 py-1 text-xs bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 text-amber-200 rounded"
              >Resolve</button>
              <button
                type="button"
                disabled={saving}
                onClick={() => {
                  setResolving(false);
                  setEditing(prev => !prev);
                }}
                className="px-2.5 py-1 text-xs bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 text-gray-100 rounded"
              >{editing ? 'Close Edit' : 'Edit'}</button>
            </div>
            {actionError && (
              <p role="alert" className="mt-2 text-xs text-red-400">{actionError}</p>
            )}
            {resolving && (
              <StorylineResolveForm
                storylineName={story.name}
                initialNote={story.planned_blowoff}
                saving={saving}
                onCancel={() => setResolving(false)}
                onConfirm={async (resolution) => {
                  await mutateStoryline({
                    status: 'resolved',
                    ...(resolution ? { resolution } : {}),
                  });
                }}
              />
            )}
            {editing && (
              <StorylineEditForm
                initial={{
                  name: story.name,
                  storyline_type: story.storyline_type,
                  description: story.description,
                  planned_blowoff: story.planned_blowoff,
                  participants,
                }}
                roster={roster}
                saving={saving}
                onCancel={() => setEditing(false)}
                onSave={mutateStoryline}
              />
            )}
          </section>
        )}

        {story.plan && (
          <section aria-label="The plan" className="space-y-1">
            <h2 className="heading-display text-sm font-semibold text-gray-300">The plan: {story.plan.label.toLowerCase()}{story.plan.destination ? `, ending at ${story.plan.destination.name}` : ''}</h2>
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
    </PageShell>
  );
}
