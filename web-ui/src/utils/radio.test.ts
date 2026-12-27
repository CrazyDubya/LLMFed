import { expect, it } from 'vitest';
import type { MatchCommentary } from '../api/client';
import { pickVoices, radioScript, type RadioSpot } from './radio';

const spot = (description: string, over: Partial<RadioSpot> = {}): RadioSpot =>
  ({ description, is_near_fall: false, is_finisher: false, is_finish: false, highlight_tier: 1, ...over });
const booth = {
  team: { pbp: { name: 'Lee' }, color: { name: 'Max' } }, recap: 'What a night.',
  intro: [{ speaker: 'pbp', name: 'Lee', line: 'Welcome.' }],
  lines: [{ spot_index: 1, speaker: 'pbp', name: 'Lee', line: 'Suplex!' }, { spot_index: 1, speaker: 'color', name: 'Max', line: 'Lucky.' }],
} as unknown as MatchCommentary;

it('reads the opening, the called moments and the recap, louder when it matters', () => {
  const lines = radioScript([spot('a hold'), spot('a suplex', { is_near_fall: true }), spot('the pin', { is_finish: true, highlight_tier: 3 })], booth);
  expect(lines.map(l => `${l.name}: ${l.text}`)).toEqual(['Lee: Welcome.', 'Lee: Suplex!', 'Max: Lucky.', 'Lee: the pin', 'Lee: What a night.']);
  expect(lines[1].noise).toBeLessThan(lines[3].noise);
});

it('still has the big moments with nobody in the booth, by their place in a pruned log', () => {
  expect(radioScript([spot('quiet'), spot('the pin', { is_finish: true })], null).map(l => l.text)).toEqual(['the pin']);
  expect(radioScript([spot('late', { index: 1 })], booth).map(l => l.text)).toContain('Suplex!');
});

it('finds two voices, or makes do', () => {
  const voices = [{ name: 'Fr', lang: 'fr-FR' }, { name: 'A', lang: 'en-US' }, { name: 'B', lang: 'en-GB' }];
  expect(pickVoices(voices).map(v => v?.name)).toEqual(['A', 'B']);
  expect(pickVoices(voices.slice(0, 2)).map(v => v?.name)).toEqual(['A', 'A']);
  expect(pickVoices([])).toEqual([null, null]);
});
