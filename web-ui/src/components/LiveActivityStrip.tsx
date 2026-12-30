import { useRealtimeOptional } from '../context/RealtimeContext';

interface LiveActivityStripProps {
  worldId: string;
  /** Optional active show name fallback when known locally before a delta arrives. */
  activeShowName?: string | null;
  className?: string;
}

/**
 * Compact Fight-poster live activity strip showing stream health, active live show,
 * recent ready-check updates, and latest live reaction.
 */
export default function LiveActivityStrip({ worldId, activeShowName, className = '' }: LiveActivityStripProps) {
  const realtime = useRealtimeOptional();
  if (!realtime) return null;

  const isTargetWorld = realtime.activeWorldId === worldId;
  const state = isTargetWorld ? realtime.worldConnectionState : 'offline';
  const activity = realtime.activityByWorld[worldId];

  const dotClass = state === 'connected'
    ? 'bg-green-400'
    : state === 'reconnecting'
      ? 'bg-amber-400 animate-pulse'
      : 'bg-red-500';

  const statusText = state === 'connected'
    ? 'World stream connected'
    : state === 'reconnecting'
      ? 'Reconnecting to world stream…'
      : 'World stream offline';

  const showName = activity?.activeShowName ?? activeShowName ?? null;
  const parts: string[] = [statusText];

  if (showName) {
    if (activity?.watchers && activity.watchers > 0) {
      parts.push(`${activity.watchers} watching ${showName}`);
    } else {
      parts.push(`Live: ${showName}`);
    }
  }
  if (activity?.lastTurnUpdate) {
    parts.push(activity.lastTurnUpdate);
  }
  if (activity?.lastReaction) {
    parts.push(`Last reaction: ${activity.lastReaction}`);
  }

  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="live-activity-strip"
      className={`w-full bg-inset border border-gray-800 border-l-4 border-l-amber-600 px-3 py-1.5 text-xs text-gray-300 ${className}`}
    >
      <div className="flex items-center gap-2 min-w-0">
        <span aria-hidden="true" className={`w-2 h-2 shrink-0 ${dotClass}`} />
        <span className="truncate">{parts.join(' · ')}</span>
      </div>
    </div>
  );
}
