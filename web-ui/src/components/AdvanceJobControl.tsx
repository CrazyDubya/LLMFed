import { useEffect, useRef, useState } from 'react';
import { api, type AdvanceJob } from '../api/client';
import { useLatestAdvanceEvent, type WorldEvent, type WorldEventStore } from '../hooks/useWorldSocket';
import { getErrorMessage } from '../utils/errors';
import { StatusBanner } from './ui';

interface Props {
  worldId: string;
  /** The world's live feed, newest first. Progress arrives as `advance` messages. */
  events?: WorldEvent[];
  wsConnected?: boolean;
  /** External WebSocket event store for selective advance-event subscription. */
  eventStore?: WorldEventStore;
  disabled?: boolean;
  /** Notifies the parent when a background advance job starts or stops running. */
  onRunningChange?: (running: boolean) => void;
}

/** Keep whichever copy of the same job is further along. */
function newer(prev: AdvanceJob | null, next: AdvanceJob): AdvanceJob {
  if (prev && prev.id === next.id) {
    if (prev.status !== 'running' || prev.days_done > next.days_done) return prev;
    if (prev.stop_requested && !next.stop_requested) return { ...next, stop_requested: true };
  }
  return next;
}

const POLL_INTERVAL_MS = 2000;

function outcome(job: AdvanceJob): string {
  if (job.status === 'failed') return job.error || 'The advance stopped early. The days before it were kept.';
  if (job.status === 'stopped' && job.note) return `Stopped: ${job.note}`;
  if (job.status === 'stopped') return `Stopped after ${job.days_done} day${job.days_done === 1 ? '' : 's'}.`;
  if (job.ppv_name) return `${job.ppv_name} is tomorrow. Its card is open to book.`;
  return '';
}

/** Advance to the day before the next PPV, in the background, with a progress bar and Stop. */
export default function AdvanceJobControl({ worldId, events, wsConnected, eventStore, disabled, onRunningChange }: Props) {
  const [job, setJob] = useState<AdvanceJob | null>(null);
  const [error, setError] = useState('');
  const [starting, setStarting] = useState(false);
  const onRunningChangeRef = useRef(onRunningChange);
  onRunningChangeRef.current = onRunningChange;

  const isRunning = job?.status === 'running';
  useEffect(() => {
    onRunningChangeRef.current?.(isRunning);
  }, [isRunning]);

  useEffect(() => () => {
    onRunningChangeRef.current?.(false);
  }, []);

  // Pick up an advance that was already running, say after a reload.
  useEffect(() => {
    let live = true;
    api.getAdvance(worldId)
      .then(current => { if (live && current?.status === 'running') setJob(prev => newer(prev, current)); })
      .catch(() => {});
    return () => { live = false; };
  }, [worldId]);

  const latestAdvanceEvent = useLatestAdvanceEvent(eventStore);
  const latest = (eventStore
    ? latestAdvanceEvent?.job
    : events?.find(ev => ev.type === 'advance')?.job) as AdvanceJob | undefined;
  useEffect(() => {
    if (latest && latest.world_id === worldId) setJob(prev => newer(prev, latest));
  }, [latest, worldId]);

  const runningJobId = job?.world_id === worldId && job.status === 'running' ? job.id : null;
  useEffect(() => {
    if (!runningJobId) return;

    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const current = await api.getAdvance(worldId);
        if (live && current) {
          setJob(prev => prev?.id === runningJobId ? newer(prev, current) : prev);
        }
      } catch {
        // A failed status check should not interrupt the advance or stop future checks.
      } finally {
        if (live) timer = setTimeout(refresh, POLL_INTERVAL_MS);
      }
    };

    timer = setTimeout(refresh, wsConnected ? 0 : POLL_INTERVAL_MS);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [runningJobId, worldId, wsConnected]);

  const start = async () => {
    setStarting(true);
    setError('');
    try {
      const started = await api.startAdvance(worldId, { until: 'next_ppv' });
      setJob(prev => newer(prev, started));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setStarting(false);
    }
  };

  const stop = async () => {
    setError('');
    try {
      const stopping = await api.stopAdvance(worldId);
      setJob(prev => newer(prev, stopping));
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  if (runningJobId && job) {
    const label = job.ppv_name ? `Advancing to ${job.ppv_name}` : job.skip_id ? 'Skipping ahead' : 'Advancing';
    return (
      <div className="flex items-center gap-2 text-sm text-gray-300" role="status">
        <span>{label}: day {job.days_done} of {job.days_total}</span>
        <progress className="h-2 w-24" value={job.days_done} max={job.days_total} aria-label={label} />
        <button
          onClick={stop}
          disabled={job.stop_requested}
          className="rounded border border-gray-600 px-2 py-1 text-xs text-gray-300 hover:bg-gray-800 disabled:opacity-50"
        >
          {job.stop_requested ? 'Stopping...' : 'Stop'}
        </button>
        {error && <span className="text-xs text-red-400" role="alert">{error}</span>}
      </div>
    );
  }

  const note = job ? outcome(job) : '';
  return (
    <div className="flex items-center gap-2">
      <button
        onClick={start}
        disabled={disabled || starting}
        className="px-4 py-2 bg-amber-800 hover:bg-amber-700 disabled:bg-gray-700 text-white rounded text-sm transition-colors"
      >
        To next PPV
      </button>
      {error && <StatusBanner tone="error" as="span">{error}</StatusBanner>}
      {note && (
        <StatusBanner
          as="span"
          variant="inline"
          tone={error || job?.status === 'failed' ? 'error' : 'status'}
          className="text-xs"
        >
          {note}
        </StatusBanner>
      )}
    </div>
  );
}
