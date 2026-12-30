import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type CareerView } from '../api/client';
import { formatDollars } from '../utils/currency';
import { getErrorMessage } from '../utils/errors';
import { careerLabel, isCareer } from '../utils/career';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface CareerModePanelProps {
  worldId: string;
  wrestlerId: string;
  /** Changes when the day moves on, so the career is read again. */
  dayKey?: string | null;
}

const box = 'rounded bg-surface p-3 space-y-2';
const button = 'px-2 py-1 rounded text-xs border border-gray-700 text-gray-200 hover:border-gray-500 disabled:opacity-50';
const field = 'w-full rounded bg-panel border border-gray-700 px-2 py-1 text-xs text-gray-200';

/** The wrestler's own career moves: character pitch, agent, working hurt, gigs, posts and farewell. */
export default function CareerModePanel({ worldId, wrestlerId, dayKey }: CareerModePanelProps) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pitch, setPitch] = useState({ gimmick_name: '', archetype: '', alignment: 'face', pitch: '' });
  const [post, setPost] = useState({ text: '', tone: 'hype', target: '' });
  const [tour, setTour] = useState(5);
  const [confirmRetire, setConfirmRetire] = useState(false);

  const queryKey = ['career', worldId, wrestlerId, dayKey ?? null] as const;
  const { data: career = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getCareer(worldId, wrestlerId, signal);
      return isCareer(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!career) return null;
  const { wrestler, options } = career;

  async function act(step: () => Promise<CareerView>, after?: () => void) {
    setBusy(true);
    setError('');
    try {
      const next = await step();
      if (isCareer(next)) queryClient.setQueryData<CareerView | null>(queryKey, next);
      after?.();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const archetype = pitch.archetype || options.archetypes[0];
  const bookerLine = career.booker === 'player' ? 'Your promoter decides.'
    : career.booker === 'ai' ? 'The booker decides on the spot.' : 'As a free agent, it\'s your call.';

  return (
    <section aria-labelledby="career-mode" className="mt-6 border-t border-gray-800 pt-5 space-y-3">
      <SectionHeading as="h2" variant="panel" id="career-mode" className="text-white font-medium">Your career moves</SectionHeading>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      <div className={box}>
        <p className="text-xs text-gray-400">
          Character: <span className="text-amber-300">{career.character?.name ?? wrestler.name}</span>
          {career.character && <> ({careerLabel(career.character.archetype)}, staleness {career.character.staleness})</>}
        </p>
        {!wrestler.is_active ? null : career.pending_pitch ? (
          <p className="text-xs text-gray-300">Your pitch for {career.pending_pitch.gimmick_name} is with the promoter.</p>
        ) : career.can_pitch_from ? (
          <p className="text-xs text-gray-500">The booker will hear a new pitch from {career.can_pitch_from}.</p>
        ) : (
          <form className="space-y-2" onSubmit={e => {
            e.preventDefault();
            void act(() => api.pitchCharacter(worldId, wrestlerId, { ...pitch, archetype }),
              () => setPitch({ gimmick_name: '', archetype: '', alignment: 'face', pitch: '' }));
          }}>
            <p className="text-xs text-gray-500">Pitch a new character. {bookerLine}</p>
            <input aria-label="Character name" className={field} maxLength={100} placeholder="Character name"
              value={pitch.gimmick_name} onChange={e => setPitch({ ...pitch, gimmick_name: e.target.value })} />
            <div className="flex gap-2">
              <select aria-label="Character type" className={field} value={archetype}
                onChange={e => setPitch({ ...pitch, archetype: e.target.value })}>
                {options.archetypes.map(a => <option key={a} value={a}>{careerLabel(a)}</option>)}
              </select>
              <select aria-label="Alignment" className={field} value={pitch.alignment}
                onChange={e => setPitch({ ...pitch, alignment: e.target.value })}>
                {options.alignments.map(a => <option key={a} value={a}>{careerLabel(a)}</option>)}
              </select>
            </div>
            <textarea aria-label="Your pitch" className={field} maxLength={500} rows={2} placeholder="Who is this character?"
              value={pitch.pitch} onChange={e => setPitch({ ...pitch, pitch: e.target.value })} />
            <button type="submit" className={button} disabled={busy || !pitch.gimmick_name.trim() || !pitch.pitch.trim()}>
              Pitch it
            </button>
          </form>
        )}
      </div>

      {wrestler.is_active && (
        <>
          <div className={box}>
            <label className="block text-xs text-gray-400" htmlFor="career-agent">Agent for contract talks</label>
            <select id="career-agent" className={field} value={career.agent} disabled={busy}
              onChange={e => void act(() => api.setCareerAgent(worldId, wrestlerId, e.target.value))}>
              {options.agents.map(a => <option key={a.key} value={a.key}>{a.title}</option>)}
            </select>
            <p className="text-[11px] text-gray-500">{options.agents.find(a => a.key === career.agent)?.detail}</p>
          </div>

          {(wrestler.is_injured || career.hurt_until) && (
            <div className={box}>
              {career.hurt_until ? (
                <>
                  <p className="text-xs text-gray-300">You're working hurt until {career.hurt_until}. Each match could make it worse.</p>
                  <button type="button" className={button} disabled={busy}
                    onClick={() => void act(() => api.workHurt(worldId, wrestlerId, false))}>Sit out and heal</button>
                </>
              ) : (
                <>
                  <p className="text-xs text-gray-300">You're injured until {wrestler.injury_return_date}.</p>
                  <button type="button" className={button} disabled={busy}
                    onClick={() => void act(() => api.workHurt(worldId, wrestlerId, true))}>Work hurt</button>
                </>
              )}
            </div>
          )}

          <div className={box}>
            <p className="text-xs text-gray-400">
              Side gigs: <span className="text-gray-200">{formatDollars(career.side_earnings)}</span> earned so far
              {career.can_gig_from && <> · next one from {career.can_gig_from}</>}
            </p>
            <div className="flex flex-wrap gap-1">
              {options.gigs.map(g => (
                <button key={g.key} type="button" className={button} title={g.detail}
                  disabled={busy || !!career.can_gig_from}
                  onClick={() => void act(() => api.takeSideGig(worldId, wrestlerId, g.key))}>{g.title}</button>
              ))}
            </div>
          </div>

          <div className={box}>
            {career.posted_today ? (
              <p className="text-xs text-gray-500">You've posted today.</p>
            ) : (
              <form className="space-y-2" onSubmit={e => {
                e.preventDefault();
                void act(() => api.postSocial(worldId, wrestlerId, {
                  text: post.text, tone: post.tone,
                  target_wrestler_id: post.tone === 'callout' ? post.target : undefined,
                }), () => setPost({ text: '', tone: 'hype', target: '' }));
              }}>
                <textarea aria-label="Post" className={field} maxLength={280} rows={2} placeholder="Say something to the fans"
                  value={post.text} onChange={e => setPost({ ...post, text: e.target.value })} />
                <div className="flex gap-2">
                  <select aria-label="Tone" className={field} value={post.tone}
                    onChange={e => setPost({ ...post, tone: e.target.value })}>
                    {options.tones.map(t => <option key={t.key} value={t.key}>{t.title}</option>)}
                  </select>
                  {post.tone === 'callout' && (
                    <select aria-label="Who you're calling out" className={field} value={post.target}
                      onChange={e => setPost({ ...post, target: e.target.value })}>
                      <option value="">Pick someone</option>
                      {options.callout_targets.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
                    </select>
                  )}
                </div>
                <button type="submit" className={button}
                  disabled={busy || !post.text.trim() || (post.tone === 'callout' && !post.target)}>Post</button>
              </form>
            )}
          </div>
        </>
      )}

      <div className={box}>
        <p className="text-xs text-gray-400">
          Legacy score <span className="text-amber-300 font-semibold">{career.legacy.score}</span>
          {' '}(Hall of Fame bar {career.legacy.hall_of_fame_bar}) · {career.legacy.title_reigns} title reigns
          {career.legacy.hall_of_famer && <> · Hall of Famer</>}
        </p>
        {!wrestler.is_active ? (
          <p className="text-xs text-gray-300">You've retired.</p>
        ) : career.farewell_shows_left ? (
          <p className="text-xs text-gray-300">Farewell tour: {career.farewell_shows_left} matches left.</p>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-gray-400" htmlFor="career-tour">Farewell tour of</label>
            <select id="career-tour" className="rounded bg-panel border border-gray-700 px-2 py-1 text-xs text-gray-200"
              value={tour} onChange={e => setTour(Number(e.target.value))}>
              {Array.from({ length: options.farewell_max }, (_, i) => i + 1).map(n => <option key={n} value={n}>{n}</option>)}
            </select>
            <span className="text-xs text-gray-400">matches</span>
            <button type="button" className={button} disabled={busy}
              onClick={() => void act(() => api.announceFarewell(worldId, wrestlerId, tour))}>Announce it</button>
            {confirmRetire ? (
              <>
                <button type="button" className={`${button} border-red-700 text-red-300`} disabled={busy}
                  onClick={() => void act(() => api.announceFarewell(worldId, wrestlerId, 0), () => setConfirmRetire(false))}>
                  Yes, retire now
                </button>
                <button type="button" className={button} onClick={() => setConfirmRetire(false)}>Keep going</button>
              </>
            ) : (
              <button type="button" className={button} onClick={() => setConfirmRetire(true)}>Retire now</button>
            )}
          </div>
        )}
      </div>

      {career.moves.length > 0 && (
        <ul className="space-y-1" aria-label="Recent career moves">
          {career.moves.map(m => (
            <li key={m.id} className="text-[11px] text-gray-400">
              <span className="text-gray-500">{m.move_date}</span> {m.outcome}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
