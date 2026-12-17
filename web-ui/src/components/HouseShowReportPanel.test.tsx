// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';

afterEach(cleanup);
import HouseShowReportPanel from './HouseShowReportPanel';

it('lists each pairing with its verdict and who shook off rust', () => {
  render(<HouseShowReportPanel report={{
    region: 'Midwest',
    rust_shaken_off: ['Big Vic'],
    pairings: [
      { match_id: 'm1', wrestler_ids: ['a', 'b'], wrestlers: ['Ace', 'Blade'], rating: 3.8, verdict: 'worth a TV slot' },
      { match_id: 'm2', wrestler_ids: ['c', 'd'], wrestlers: ['Cole', 'Dash'], rating: 2.1, verdict: 'needs work' },
    ],
  }} />);
  const rows = screen.getAllByTestId('house-pairing');
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain('Ace vs Blade');
  expect(rows[0].textContent).toContain('3.8: worth a TV slot');
  expect(rows[1].textContent).toContain('needs work');
  expect(screen.getByTestId('house-rust').textContent).toContain('Big Vic');
  expect(screen.getByText('House show report (Midwest)')).toBeTruthy();
});

it('says so when the card had no matches and hides the rust line', () => {
  render(<HouseShowReportPanel report={{ region: null, rust_shaken_off: [], pairings: [] }} />);
  expect(screen.getByText('No matches on this card.')).toBeTruthy();
  expect(screen.queryByTestId('house-rust')).toBeNull();
});
