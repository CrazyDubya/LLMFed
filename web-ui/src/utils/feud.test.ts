import { describe, expect, it } from 'vitest';
import { recordLine } from './feud';

const sides = [{ wrestler_id: 'a', name: 'Ace' }, { wrestler_id: 'b', name: 'Brute' }];

describe('recordLine', () => {
  it('says who leads', () => {
    expect(recordLine({ sides, record: { a: 1, b: 2, no_winner: 0 } })).toBe('Brute leads Ace 2 to 1.');
  });
  it('handles a tie and no matches', () => {
    expect(recordLine({ sides, record: { a: 1, b: 1, no_winner: 1 } })).toBe('Even at 1 each.');
    expect(recordLine({ sides, record: { no_winner: 0 } })).toBe('No wins either way yet.');
  });
  it('is empty without two sides', () => {
    expect(recordLine({ sides: sides.slice(0, 1), record: {} })).toBe('');
  });
});
