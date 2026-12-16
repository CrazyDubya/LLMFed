import type { IntentStatus, WrestlerIntent } from '../api/client';

export const INTENT_TYPE_LABELS: Record<string, string> = {
  match_request: 'Match request',
  challenge: 'Challenge',
  title_shot: 'Title shot',
  feud_proposal: 'Feud pitch',
  alliance_proposal: 'Alliance pitch',
  raise_request: 'Raise',
  release_request: 'Release',
  time_off: 'Time off',
  gimmick_change: 'Gimmick change',
  booking_complaint: 'Booking complaint',
};

export const INTENT_STATUS_LABELS: Record<IntentStatus, string> = {
  pending: 'Waiting',
  granted: 'Granted',
  denied: 'Turned down',
  expired: 'Went unanswered',
  fulfilled: 'Done',
};

export const INTENT_STATUS_CLASSES: Record<IntentStatus, string> = {
  pending: 'bg-amber-900/40 text-amber-300',
  granted: 'bg-green-900/40 text-green-300',
  denied: 'bg-red-900/40 text-red-300',
  expired: 'bg-gray-800 text-gray-400',
  fulfilled: 'bg-blue-900/40 text-blue-300',
};

export function intentTypeLabel(type: string): string {
  return INTENT_TYPE_LABELS[type] ?? type.replace(/_/g, ' ');
}

/** One plain sentence saying what the wrestler wants. */
export function describeIntent(intent: WrestlerIntent, includeName = true): string {
  const who = includeName ? (intent.wrestler_name ?? 'A wrestler') : 'You';
  const wants = includeName ? 'wants' : 'want';
  const target = intent.target_wrestler_name ?? 'someone';
  const stipulation = typeof intent.payload?.stipulation === 'string' ? intent.payload.stipulation : null;
  switch (intent.intent_type) {
    case 'title_shot':
      return `${who} ${wants} a title shot`;
    case 'challenge':
      return intent.target_wrestler_id
        ? `${who} ${wants} a match with ${target}${stipulation ? ` (${stipulation})` : ''}`
        : `${who} ${wants} a ${stipulation ?? 'challenge'} match`;
    case 'feud_proposal':
      return `${who} ${wants} a feud with ${target}`;
    case 'alliance_proposal':
      return `${who} ${wants} to team up with ${target}`;
    case 'raise_request':
      return `${who} ${wants} a raise`;
    case 'release_request':
      return `${who} ${wants} out of their contract`;
    case 'time_off':
      return `${who} ${wants} some time off to rest`;
    case 'gimmick_change':
      return `${who} ${wants} a new gimmick`;
    case 'booking_complaint': {
      const days = typeof intent.payload?.days_unused === 'number' ? intent.payload.days_unused : null;
      const complains = includeName ? 'says they' : 'say you';
      return `${who} ${complains} haven't been booked${days ? ` in ${days} days` : ' in weeks'}`;
    }
    case 'match_request':
    default:
      return `${who} ${wants} a match on the next card`;
  }
}

/** What it costs to turn the ask down or leave it unanswered, if the ask says. */
export function intentCost(intent: WrestlerIntent): string | null {
  const cost = intent.payload?.cost;
  return typeof cost === 'string' && cost.trim() ? cost : null;
}

/** Feed lines about the booker and wrestlers' requests. */
export function isBookerLine(line: string): boolean {
  return line.startsWith('[BOOKER]') || line.startsWith('[LOCKER ROOM]') || line.includes('asked the booker');
}
