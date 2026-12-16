import { describe, expect, it } from 'vitest';
import { formatSurprise, surpriseLeakNote } from './surprise';

describe('formatSurprise', () => {
  it('is null for an ordinary segment', () => {
    expect(formatSurprise({ is_completed: false })).toBeNull();
  });

  it('names the wrestler before the show', () => {
    expect(formatSurprise({ surprise_type: 'debut', is_completed: false, promo_speaker: { name: 'Nova' } }))
      .toBe('Secret debut: Nova');
    expect(formatSurprise({ surprise_type: 'legend', is_completed: false, promo_speaker: { name: 'Old Timer' } }))
      .toBe('Legend, one night only: Old Timer');
  });

  it('gives the pop once the show has run', () => {
    expect(formatSurprise({ surprise_type: 'return', is_completed: true, surprise_pop: 21 }))
      .toBe('Secret return · pop 21');
  });
});

describe('surpriseLeakNote', () => {
  it('warns only when the press found out', () => {
    expect(surpriseLeakNote({ surprise_type: 'debut', is_completed: false })).toBeNull();
    expect(surpriseLeakNote({ surprise_type: 'debut', surprise_leaked: true, is_completed: false }))
      .toContain('pop will be half');
    expect(surpriseLeakNote({ surprise_type: 'debut', surprise_leaked: true, is_completed: true }))
      .toContain('pop was half');
  });
});
