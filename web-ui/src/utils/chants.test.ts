import { expect, it } from 'vitest';
import { chantsFor, levelFor, loudestSegment, meterValue, type ChantInput } from './chants';

const base: ChantInput = {
  matchId: 'm1', crowdHeat: 50, rating: null, finishType: 'pinfall', isTitleMatch: false,
  stipulation: null, winnerName: 'Atlas', fanMix: null,
};

it('blends crowd heat with the match rating for the meter', () => {
  expect(meterValue(50, null)).toBe(50);
  expect(meterValue(90, 5)).toBe(94);
  expect(meterValue(150, -1)).toBe(60);
  expect([levelFor(20), levelFor(45), levelFor(65), levelFor(85)]).toEqual(['quiet', 'warm', 'hot', 'electric']);
});

it('a dead crowd chants boring and nothing else', () => {
  const result = chantsFor({ ...base, crowdHeat: 10, rating: 1 });
  expect(result.level).toBe('quiet');
  expect(result.chants).toHaveLength(1);
  expect(['Boring! Boring!', 'We want tables!', 'This is boring!']).toContain(result.chants[0]);
});

it('a DQ or count-out gets booed first', () => {
  const result = chantsFor({ ...base, crowdHeat: 70, finishType: 'disqualification' });
  expect(['Bull****! Bull****!', 'Restart the match!', 'That’s not fair!']).toContain(result.chants[0]);
});

it('a hot title win gets "You deserve it" for the winner', () => {
  const result = chantsFor({ ...base, crowdHeat: 85, rating: 4.5, isTitleMatch: true });
  expect(result.level).toBe('electric');
  expect(result.chants).toContain('You deserve it! (for Atlas)');
  expect(result.chants.length).toBeLessThanOrEqual(3);
});

it('the biggest fan group shapes the chants', () => {
  expect(loudestSegment({ casual: 100, hardcore: 400, smark: 50 })).toBe('hardcore');
  expect(loudestSegment({})).toBeNull();
  const result = chantsFor({ ...base, crowdHeat: 55, fanMix: { casual: 10, hardcore: 500 } });
  expect(result.chants.some(c => ['This is wrestling!', 'Holy ****!', 'Hardcore! Hardcore!'].includes(c))).toBe(true);
});

it('gives the same chants for the same match every time', () => {
  const input = { ...base, crowdHeat: 75, rating: 3.5, fanMix: { smark: 9, casual: 3 } };
  expect(chantsFor(input)).toEqual(chantsFor(input));
});

it('never names a winner when there is none', () => {
  const result = chantsFor({ ...base, crowdHeat: 65, winnerName: null, finishType: 'draw', fanMix: { family: 10 } });
  expect(result.chants.join(' ')).not.toContain('{winner}');
  expect(result.chants.join(' ')).not.toContain('null');
});
