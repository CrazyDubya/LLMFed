import type { BackstageIncident, IncidentResponseKind } from '../api/client';

const RESPONSE_LABELS: Record<IncidentResponseKind, string> = {
  fine: 'Fine',
  suspend: 'Suspend',
  talk: 'Talk to them',
  storyline: 'Make it a storyline',
};

export function money(n: number): string {
  return `$${Math.round(n).toLocaleString('en-US')}`;
}

/** The label on a response button, with the fine's amount where there is one. */
export function responseLabel(incident: BackstageIncident, response: IncidentResponseKind): string {
  if (response === 'fine' && incident.fine_preview != null) return `Fine ${money(incident.fine_preview)}`;
  return RESPONSE_LABELS[response];
}

/** What each response does, in a line, for the button's title. */
export function responseHint(response: IncidentResponseKind): string {
  switch (response) {
    case 'fine': return "A week's pay back to you. They're sore; whoever they wronged feels looked after.";
    case 'suspend': return 'No bookings while it lasts. Hardest on them; the room sees it was taken seriously.';
    case 'talk': return 'A quiet word. Nobody loses anything, and nobody feels much better.';
    case 'storyline': return 'Put it on TV as a feud. Both get airtime and the bad blood heats up.';
  }
}

/** Who was involved, as a short line. */
export function whoLine(incident: BackstageIncident): string {
  const a = incident.wrestler?.name ?? 'Someone';
  return incident.other ? `${a} and ${incident.other.name}` : a;
}

/** How a closed incident ended. */
export function closedLine(incident: BackstageIncident): string {
  if (incident.status === 'ignored') return 'Left alone. The locker room noticed.';
  if (incident.status === 'void') return 'Dropped: someone involved left.';
  return incident.outcome ?? 'Handled.';
}
