// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import QuarterHourChart from './QuarterHourChart';

it('lists each segment with its viewers and marks the biggest gain and loss', () => {
  render(<QuarterHourChart points={[
    { segment_id: 'a', position: 1, label: 'Opener', segment_type: 'match', minute: 0,
      viewers: 1_900_000, delta: -50_000, change: 0, mark: null },
    { segment_id: 'b', position: 2, label: 'Promo', segment_type: 'promo', minute: 15,
      viewers: 1_700_000, delta: -200_000, change: -0.1, mark: 'lost_most' },
    { segment_id: 'c', position: 3, label: 'Main event', segment_type: 'match', minute: 25,
      viewers: 2_000_000, delta: 300_000, change: 0.1, mark: 'gained_most' },
  ]} />);
  const rows = screen.getAllByTestId('quarter-hour');
  expect(rows).toHaveLength(3);
  expect(rows[1].textContent).toContain('Lost most');
  expect(rows[1].textContent).toContain('1.70M');
  expect(rows[1].textContent).toContain('-200K');
  expect(rows[2].textContent).toContain('Gained most');
  expect(rows[2].textContent).toContain('+300K');
});
