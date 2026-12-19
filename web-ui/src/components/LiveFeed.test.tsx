// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import LiveFeed from './LiveFeed';

afterEach(cleanup);

it('puts booker answers and requests first in a day and highlights them', () => {
  const events = [
    'A quiet day at the gym',
    'Contract renewed',
    "[BOOKER] Booker turned down Atlas Stone's match request",
    'Rain delays the house show',
    'Merch sales up',
    'Blake Mercer wants a title shot (asked the booker)',
  ];
  const { container } = render(
    <LiveFeed connected events={[{ type: 'tick', game_date: '2026-03-03', events }]} />,
  );
  const lines = [...container.querySelectorAll('.border-l')].map(el => el.textContent);
  expect(lines.slice(0, 2)).toEqual([
    "[BOOKER] Booker turned down Atlas Stone's match request",
    'Blake Mercer wants a title shot (asked the booker)',
  ]);
  expect(container.querySelectorAll('[data-booker]').length).toBe(2);
  expect(screen.getByText('+1 more')).toBeDefined();
});

it('exposes a keyboard-focusable scroll region for live feed events', () => {
  render(<LiveFeed connected events={[{ type: 'connected' }]} />);
  const region = screen.getByRole('region', { name: 'Live feed events' });
  expect(region.getAttribute('tabindex')).toBe('0');
  expect(region.textContent).toContain('Connected to live feed');
});
