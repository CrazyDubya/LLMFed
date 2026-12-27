// How a singles match's story reads: its parts in order and what the rating made of them.

export type MatchPhase = 'shine' | 'control' | 'hope' | 'comeback' | 'finish';

export interface MatchStory {
  beats: string[];
  finish_fit: string;
  rating_change: number;
}

export const PHASE_LABEL: Record<MatchPhase, string> = {
  shine: 'Shine',
  control: 'Heat',
  hope: 'Hope spots',
  comeback: 'Comeback',
  finish: 'Finish',
};

const BEAT_LABEL: Record<string, string> = {
  shine: 'a shine',
  heat: 'heat',
  hope: 'hope spots',
  comeback: 'a comeback',
  size: 'the big lift',
};

export function phaseLabel(phase: string | null | undefined): string | null {
  return phase && phase in PHASE_LABEL ? PHASE_LABEL[phase as MatchPhase] : null;
}

function list(items: string[]): string {
  if (items.length <= 1) return items.join('');
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`;
}

export function storySummary(story: MatchStory | null | undefined): string | null {
  if (!story) return null;
  const beats = story.beats.map(beat => BEAT_LABEL[beat] ?? beat);
  const parts: string[] = [];
  parts.push(beats.length ? `Hit ${list(beats)}` : 'No clear story');
  if (story.finish_fit && story.finish_fit !== 'neutral') parts.push(story.finish_fit);
  const change = story.rating_change;
  const sign = change > 0 ? '+' : '';
  const stars = change ? ` (${sign}${change.toFixed(2)} stars)` : '';
  return `${parts.join(', ')}${stars}.`;
}
