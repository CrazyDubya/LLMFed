// @vitest-environment jsdom
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { createWorldEventStore } from '../hooks/useWorldSocket';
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

it('reads buffered events on late mount and updates from eventStore', () => {
  const store = createWorldEventStore('w1');
  store.push('w1', { type: 'tick', game_date: '2026-03-01', events: ['Buffered event'] });

  render(<LiveFeed connected eventStore={store} />);
  expect(screen.getByText('Buffered event')).toBeDefined();
  expect(screen.getByText('1 events')).toBeDefined();

  act(() => {
    store.push('w1', { type: 'tick', game_date: '2026-03-02', events: ['Live event'] });
  });
  expect(screen.getByText('Live event')).toBeDefined();
  expect(screen.getByText('2 events')).toBeDefined();
});

it('exposes a keyboard-focusable scroll region for live feed events', () => {
  render(<LiveFeed connected events={[{ type: 'connected' }]} />);
  const region = screen.getByRole('log', { name: 'Live feed events' });
  expect(region.getAttribute('tabindex')).toBe('0');
  expect(region.textContent).toContain('Connected to live feed');
});
