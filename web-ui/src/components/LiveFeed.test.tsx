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

it('exposes a persistent polite log region before and after events arrive', () => {
  const { rerender } = render(<LiveFeed connected events={[]} />);
  const log = screen.getByRole('log', { name: 'Live feed events' });
  expect(log.getAttribute('aria-live')).toBe('polite');
  expect(log.getAttribute('aria-relevant')).toBe('additions text');
  expect(log.textContent).toContain('Waiting for events...');

  rerender(
    <LiveFeed
      connected
      events={[{ type: 'show_completed', description: 'Friday Night Clash completed' }]}
    />,
  );
  expect(screen.getByRole('log', { name: 'Live feed events' })).toBe(log);
  expect(log.textContent).toContain('Friday Night Clash completed');
});
