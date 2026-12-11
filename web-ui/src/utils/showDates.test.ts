import { describe, expect, it } from 'vitest';
import { daysUntil, whenLabel } from './showDates';

describe('show dates', () => {
  it('counts whole days across a month end', () => {
    expect(daysUntil('2026-02-02', '2026-01-30')).toBe(3);
    expect(daysUntil('2026-01-29', '2026-01-30')).toBe(-1);
    expect(daysUntil('soon', '2026-01-30')).toBeNull();
  });

  it('says when an upcoming show is on', () => {
    expect(whenLabel('2026-01-30', '2026-01-30')).toBe('Today');
    expect(whenLabel('2026-01-31', '2026-01-30')).toBe('Tomorrow');
    expect(whenLabel('2026-02-06', '2026-01-30')).toBe('In 7 days');
    expect(whenLabel('2026-01-29', '2026-01-30')).toBeNull();
  });
});
