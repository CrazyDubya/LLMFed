import { expect, it } from 'vitest';
import { parseSeedInput } from './seed';

it('reads a typed seed', () => {
  expect(parseSeedInput('')).toEqual({ valid: true });
  expect(parseSeedInput('  ')).toEqual({ valid: true });
  expect(parseSeedInput(' 42 ')).toEqual({ valid: true, seed: 42 });
  expect(parseSeedInput('0')).toEqual({ valid: true, seed: 0 });
  expect(parseSeedInput(String(Number.MAX_SAFE_INTEGER))).toEqual({ valid: true, seed: Number.MAX_SAFE_INTEGER });
  for (const bad of ['-1', '1.5', 'abc', '1e3', '9007199254740992']) {
    expect(parseSeedInput(bad).valid).toBe(false);
  }
});
