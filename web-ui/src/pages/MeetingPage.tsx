import { useCallback, useEffect, useState } from 'react';
import { Link, Navigate } from 'react-router';
import { api, type AdvanceJob, type Meeting, type TurnStatus } from '../api/client';
import DraftCardPanel from '../components/DraftCardPanel';
import { PageShell } from '../components/ui';
import { useGame } from '../context/GameContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { getErrorMessage } from '../utils/errors';
import { TAB_LABELS, tabPath, type TabKey } from './promoterScreens';

const POLL_MS = 1500;
const button = 'rounded bg-amber-600 px-4 py-2 text-sm text-white hover:bg-amber-500 disabled:bg-gray-700';

/** One guided page a week: each decision in order, then the week itself. */
export default function MeetingPage() {
  const { worldId, playerType } = useGame();
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const [turn, setTurn] = useState<TurnStatus | null>(null);
  const [step, setStep] = useState(0);
  const [job, setJob] = useState<AdvanceJob | null>(null);
  const [error, setError] = useState('');
  const running = job?.status === 'running';

  useDocumentTitle('Monday Meeting', meeting?.federation);

  const load = useCallback(async (signal?: AbortSignal) => {
    if (!worldId) return;
    try {
      const [agenda, status] = await Promise.all([api.getMeeting(worldId, signal), api.getTurn(worldId, signal)]);
      if (!signal?.aborted) {
        setMeeting(agenda);
        setTurn(status);
      }
    } catch (e) {
      if (!signal?.aborted) setError(getErrorMessage(e));
    }
  }, [worldId]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  useEffect(() => {
    if (!worldId || !running) return;
    const timer = setInterval(() => {
      api.getAdvance(worldId).then(next => {
        if (!next) return;
        setJob(next);
        if (next.status !== 'running') {
          setStep(0);
          void load();
        }
      }).catch(() => { /* the next look will do */ });
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [worldId, running, load]);

  if (!worldId || (playerType && playerType !== 'promoter')) return <Navigate to="/setup" replace />;

  const play = async () => {
    setError('');
    try {
      setJob(await api.startAdvance(worldId, { days: 7 }));
    } catch (e) {
      setError(getErrorMessage(e));
    }
  };

  const steps = meeting?.steps ?? [];
  const current = steps[step];
  const last = step >= steps.length;

  return (
    <PageShell mainClassName="mx-auto max-w-3xl space-y-4 px-4 py-6 sm:px-6">
        <Link to="/promoter" className="text-sm text-gray-400 hover:text-gray-200">Back to the War Room</Link>
        <header>
          <h1 className="text-2xl font-bold text-amber-400">Monday meeting</h1>
          {meeting && <p className="text-sm text-gray-400">{meeting.federation}, the week from {meeting.week_of}</p>}
        </header>
        {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
        {!meeting && !error && <p className="text-sm text-gray-400">Getting the agenda ready…</p>}

        {meeting && (
          <ol className="flex flex-wrap gap-2 text-xs" aria-label="Agenda">
            {[...steps.map(s => s.title), 'Play the week'].map((title, i) => (
              <li key={title}>
                <button type="button" onClick={() => setStep(i)} disabled={running} aria-current={i === step ? 'step' : undefined}
                  className={`rounded border px-2 py-1 ${i === step ? 'border-amber-500 text-amber-300' : 'border-gray-700 text-gray-400'}`}>
                  {i + 1}. {title}{steps[i]?.items.length ? ` (${steps[i].items.length + steps[i].more})` : ''}
                </button>
              </li>
            ))}
          </ol>
        )}

        {current && (
          <section aria-labelledby="step-heading" className="space-y-3 rounded-lg border border-gray-800 bg-panel p-4">
            <h2 id="step-heading" className="heading-display text-lg text-white">{current.title}</h2>
            <p className="text-xs text-gray-400">{current.about}</p>
            {current.items.length === 0 ? <p className="text-sm text-gray-400">Nothing here this week.</p> : (
              <ul className="divide-y divide-gray-800">
                {current.items.map(item => (
                  <li key={item.show_id ?? item.text} className="space-y-2 py-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-sm text-gray-200">{item.text}</span>
                      {item.show_id
                        ? <Link className="text-xs text-amber-300 hover:underline" to={`/show/${item.show_id}/book`}>Open the card</Link>
                        : item.screen && item.screen in TAB_LABELS && (
                          <Link className="text-xs text-amber-300 hover:underline" to={tabPath(item.screen as TabKey)}>
                            Open {TAB_LABELS[item.screen as TabKey]}
                          </Link>
                        )}
                    </div>
                    {item.show_id && item.empty && <DraftCardPanel showId={item.show_id} onBooked={() => void load()} />}
                  </li>
                ))}
              </ul>
            )}
            {current.more > 0 && <p className="text-xs text-gray-500">And {current.more} more.</p>}
            <button type="button" className={button} onClick={() => setStep(s => s + 1)}>
              {step === steps.length - 1 ? 'On to the week' : `Next: ${steps[step + 1].title}`}
            </button>
          </section>
        )}

        {meeting && last && (
          <section aria-labelledby="play-heading" className="space-y-3 rounded-lg border border-gray-800 bg-panel p-4">
            <h2 id="play-heading" className="heading-display text-lg text-white">Play the week</h2>
            {running && job ? (
              <p role="status" className="text-sm text-gray-300">
                <progress className="mr-2 h-2 w-32" value={job.days_done} max={job.days_total} aria-label="The week" />
                Day {job.days_done} of {job.days_total}
              </p>
            ) : turn && !turn.can_advance ? (
              <p className="text-sm text-gray-300">
                Your side is ready. <Link className="text-amber-300 hover:underline" to={tabPath('world')}>
                  {turn.tick_mode === 'ready' ? 'Mark yourself ready' : 'The host moves the day'}</Link>
              </p>
            ) : (
              <>
                <p className="text-sm text-gray-300">Seven days, then the next meeting. A card you left empty stays empty.</p>
                <button type="button" className={button} onClick={() => void play()}>Play the week</button>
              </>
            )}
          </section>
        )}
        {job && !running && job.status !== 'done' && (
          <p role="alert" className="text-sm text-red-400">{job.error ?? `The week stopped after ${job.days_done} days.`}</p>
        )}
    </PageShell>
  );
}
