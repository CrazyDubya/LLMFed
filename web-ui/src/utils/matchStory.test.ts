import { describe, expect, it } from 'vitest';
import { phaseLabel, storySummary } from './matchStory';

describe('match story', () => {
  it('names each part of the match', () => {
    expect(phaseLabel('control')).toBe('Heat');
    expect(phaseLabel('finish')).toBe('Finish');
    expect(phaseLabel('')).toBeNull();
    expect(phaseLabel(undefined)).toBeNull();
  });

  it('sums up the beats and the finish', () => {
    expect(storySummary({ beats: ['shine', 'heat', 'hope', 'comeback'], finish_fit: 'clean blowoff', rating_change: 0.5 }))
      .toBe('Hit a shine, heat, hope spots and a comeback, clean blowoff (+0.50 stars).');
    expect(storySummary({ beats: [], finish_fit: 'cheap finish', rating_change: -0.1 }))
      .toBe('No clear story, cheap finish (-0.10 stars).');
    expect(storySummary({ beats: ['heat'], finish_fit: 'neutral', rating_change: 0 })).toBe('Hit heat.');
    expect(storySummary(null)).toBeNull();
  });
});
