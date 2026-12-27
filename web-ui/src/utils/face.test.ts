import { describe, expect, it } from 'vitest';
import type { Portrait } from '../api/client';
import { lookOf } from './face';

const who = (p: Partial<Portrait> = {}): Portrait =>
  ({ name: 'Vic Storm', seed: 4711, gender: 'male', height_cm: 185, weight_kg: 100, alignment: 'heel', age: 28, ...p });

describe('lookOf', () => {
  it('always draws the same person the same way, whatever they are called now', () => {
    expect(lookOf(who())).toEqual(lookOf(who()));
    expect(lookOf(who({ name: 'The Storm' }))).toEqual(lookOf(who()));
  });

  it('draws different people differently', () => {
    const looks = new Set(Array.from({ length: 60 }, (_, i) => JSON.stringify(lookOf(who({ seed: i * 7919 })))));
    expect(looks.size).toBeGreaterThan(55);
  });

  it('widens with weight for height', () => {
    expect(lookOf(who({ weight_kg: 150 })).shoulders).toBeGreaterThan(lookOf(who()).shoulders);
    expect(lookOf(who({ height_cm: 210 })).shoulders).toBeLessThan(lookOf(who()).shoulders);
  });

  it('keeps beards to the men and copes with nothing known', () => {
    for (let seed = 0; seed < 200; seed++) expect(lookOf(who({ seed, gender: 'female' })).beard).toBe('none');
    const bare = lookOf({ name: 'X', seed: 1 });
    expect(bare.mood).toBe('face');
    expect(bare.shoulders).toBeGreaterThan(20);
  });
});
