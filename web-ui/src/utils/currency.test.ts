import { describe, expect, it } from 'vitest';
import { formatDollars, formatUsdCurrency } from './currency';

describe('formatDollars', () => {
  it('formats positive whole and fractional amounts with en-US separators', () => {
    expect(formatDollars(0)).toBe('$0');
    expect(formatDollars(42)).toBe('$42');
    expect(formatDollars(17181.2)).toBe('$17,181');
    expect(formatDollars(1234.5)).toBe('$1,235');
  });

  it('places the minus sign before the dollar sign and avoids -$0', () => {
    expect(formatDollars(-0)).toBe('$0');
    expect(formatDollars(-0.4)).toBe('$0');
    expect(formatDollars(-0.5)).toBe('-$1');
    expect(formatDollars(-500)).toBe('-$500');
    expect(formatDollars(-17181.2)).toBe('-$17,181');
  });

  it('coalesces nullish inputs to $0', () => {
    expect(formatDollars(null)).toBe('$0');
    expect(formatDollars(undefined)).toBe('$0');
  });
});

describe('formatUsdCurrency', () => {
  it('formats fixed two-decimal USD currency by default', () => {
    expect(formatUsdCurrency(0)).toBe('$0.00');
    expect(formatUsdCurrency(42)).toBe('$42.00');
    expect(formatUsdCurrency(123.45)).toBe('$123.45');
    expect(formatUsdCurrency(-1234.5)).toBe('-$1,234.50');
  });

  it('supports custom fractional digit bounds', () => {
    const opts = { minimumFractionDigits: 0, maximumFractionDigits: 2 };
    expect(formatUsdCurrency(1200, opts)).toBe('$1,200');
    expect(formatUsdCurrency(1200.5, opts)).toBe('$1,200.5');
    expect(formatUsdCurrency(1200.55, opts)).toBe('$1,200.55');
    expect(formatUsdCurrency(-50.25, opts)).toBe('-$50.25');
  });
});
