import type { FeudStory } from '../api/client';

/** "Ace leads Brute 2 to 1", "Even at 1 each" or "No matches yet". */
export function recordLine(story: Pick<FeudStory, 'sides' | 'record'>): string {
  if (story.sides.length < 2) return '';
  const [a, b] = story.sides;
  const wa = story.record[a.wrestler_id] ?? 0;
  const wb = story.record[b.wrestler_id] ?? 0;
  if (wa === 0 && wb === 0) return 'No wins either way yet.';
  if (wa === wb) return `Even at ${wa} each.`;
  const [lead, trail, hi, lo] = wa > wb ? [a, b, wa, wb] : [b, a, wb, wa];
  return `${lead.name} leads ${trail.name} ${hi} to ${lo}.`;
}
