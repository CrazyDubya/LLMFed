import type { Portrait } from '../api/client';

/** What a wrestler looks like, worked out from who they are, so nothing is stored and the same person always looks the same. */
export type Hair = 'bald' | 'short' | 'crew' | 'mohawk' | 'long' | 'curly' | 'bun' | 'braids' | 'bob' | 'ponytail';
export type Beard = 'none' | 'stubble' | 'goatee' | 'full' | 'mustache';
export type Paint = 'none' | 'stripe' | 'mask' | 'half' | 'eyes' | 'cheeks';
export interface Look {
  skin: string; shade: string; hair: Hair; hairColor: string; beard: Beard; paint: Paint; gear: string; trim: string;
  /** Half the width of the shoulders and of the head, in a drawing 100 wide. */
  shoulders: number; head: number; mood: 'face' | 'heel' | 'tweener'; lined: boolean; strap: 0 | 1 | 2; eyes: string;
}

const SKIN: [string, string][] = [['#f3d3b8', '#ddb394'], ['#e6b98f', '#cc9a6f'], ['#cf9a6b', '#b27e50'], ['#a9734a', '#8c5b37'], ['#7f5233', '#643e25'], ['#5d3b26', '#472b1b']];
const HAIR_COLORS = ['#15110f', '#2e1d14', '#5a3a22', '#8a5a2c', '#c79a4b', '#e3d3a0', '#8f2f1c'];
const DYED = ['#c22f4e', '#2f7fc2', '#3aa35c', '#8c4bc0', '#f0efe9'];
const GEAR = ['#b5452a', '#2d5fa8', '#2f8f5b', '#7a3fa0', '#c7902b', '#1d1d22', '#a8325f', '#1f8a96', '#d9d4c5', '#5b6b2e'];
const EYES = ['#3b2a1c', '#4a6b8a', '#4f7350', '#2b2320', '#6b5a35'];

const HAIR: Record<'men' | 'women' | 'all', Hair[]> = {
  men: ['short', 'short', 'crew', 'crew', 'bald', 'mohawk', 'long', 'long', 'curly', 'bun', 'braids', 'ponytail'],
  women: ['long', 'long', 'ponytail', 'ponytail', 'bob', 'bob', 'curly', 'braids', 'bun', 'short', 'mohawk'],
  all: ['long', 'ponytail', 'bob', 'curly', 'braids', 'bun', 'short', 'crew', 'mohawk', 'bald'],
};

/** A small dice that always rolls the same for the same name. */
function dice(seed: string): (sides: number) => number {
  let h = 2166136261;
  for (const ch of seed) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
  return sides => {
    h = Math.imul(h ^ (h >>> 15), 2246822507);
    h = Math.imul(h ^ (h >>> 13), 3266489909);
    h ^= h >>> 16;
    return (h >>> 0) % sides;
  };
}
const pick = <T,>(list: readonly T[], roll: (n: number) => number): T => list[roll(list.length)];
const between = (low: number, value: number, high: number) => Math.max(low, Math.min(high, value));

export function lookOf(who: Portrait): Look {
  const roll = dice(String(who.seed));
  const [skin, shade] = pick(SKIN, roll);
  const hair = pick(HAIR[who.gender === 'female' ? 'women' : who.gender === 'male' ? 'men' : 'all'], roll);
  const dyed = roll(9) === 0;
  const grey = (who.age ?? 0) >= 45 && roll(2) === 0;
  const hairColor = grey ? '#b9b9b9' : dyed ? pick(DYED, roll) : pick(HAIR_COLORS, roll);
  const beards: Beard[] = ['none', 'none', 'stubble', 'stubble', 'goatee', 'full', 'full', 'mustache'];
  const beard = who.gender === 'male' ? pick(beards, roll) : 'none';
  const paint = roll(4) === 0 ? pick(['stripe', 'mask', 'half', 'eyes', 'cheeks'] as const, roll) : 'none';
  const gear = pick(GEAR, roll);
  const trim = pick(GEAR.filter(c => c !== gear), roll);
  // 100 kg over 185 cm is the middle. Heavier for their height is wider.
  const kilos = who.weight_kg ?? 100, tall = who.height_cm ?? 185;
  const bulk = kilos / (tall / 185) ** 2;
  return {
    skin, shade, hair, hairColor, beard, paint, gear, trim, eyes: pick(EYES, roll), strap: roll(3) as 0 | 1 | 2,
    shoulders: Math.round(between(26, 26 + (bulk - 55) * 0.24, 47)), head: Math.round(between(15, 15 + (bulk - 60) * 0.045, 20) * 10) / 10,
    mood: who.alignment === 'heel' ? 'heel' : who.alignment === 'tweener' ? 'tweener' : 'face', lined: (who.age ?? 0) >= 40,
  };
}
