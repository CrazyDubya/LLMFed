import type { MatchCommentary } from '../api/client';
import { linesBySpot } from './commentary';

export interface RadioSpot {
  index?: number; description: string; is_near_fall: boolean; is_finisher: boolean; is_finish: boolean; highlight_tier: number;
}
export interface RadioLine { speaker: 'pbp' | 'color'; name: string; text: string; /** How loud the crowd is under it, 0 to 1. */ noise: number }

function noise(spot: RadioSpot): number {
  if (spot.is_finish) return 1;
  if (spot.is_finisher || spot.is_near_fall) return 0.75;
  return spot.highlight_tier >= 2 ? 0.45 : 0.25;
}

/** What goes out on the radio: the opening, every called moment, and the recap. Big moments nobody called are read out plain. */
export function radioScript(spots: RadioSpot[], booth: MatchCommentary | null): RadioLine[] {
  const pbp = booth?.team.pbp.name ?? 'Play by play';
  const calls = linesBySpot(booth);
  const out: RadioLine[] = (booth?.intro ?? []).map(l => ({ speaker: l.speaker, name: l.name, text: l.line, noise: 0.3 }));
  spots.forEach((spot, i) => {
    const lines = calls.get(spot.index ?? i);
    if (lines) lines.forEach(l => out.push({ speaker: l.speaker, name: l.name, text: l.line, noise: noise(spot) }));
    else if (spot.is_finish || spot.highlight_tier >= 3) out.push({ speaker: 'pbp', name: pbp, text: spot.description, noise: noise(spot) });
  });
  if (booth?.recap) out.push({ speaker: 'pbp', name: pbp, text: booth.recap, noise: 0.2 });
  return out.filter(l => l.text.trim());
}

/** Two voices that sound like two people: different ones where the device has them, in the page's language first. */
export function pickVoices<V extends { name: string; lang: string }>(voices: V[], lang = 'en'): [V | null, V | null] {
  const own = voices.filter(v => v.lang.toLowerCase().startsWith(lang));
  const list = own.length ? own : voices;
  return [list[0] ?? null, list[1] ?? list[0] ?? null];
}
