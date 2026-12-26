// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { api, type WorldSearch as View } from '../api/client';
import WorldSearch from './WorldSearch';

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const view: View = {
  world_id: 'w', query: 'storm', kinds: [], hint: null,
  results: [
    { kind: 'wrestler', id: 'a', label: 'Ace Storm', detail: 'Reno, NV', path: '/wrestlers/a' },
    { kind: 'stable', id: 'st', label: 'Storm Front', detail: 'Night Fight', path: null },
  ],
};

function setup() {
  return render(<MemoryRouter><WorldSearch worldId="w" /></MemoryRouter>);
}

async function typeAndWait(text: string) {
  fireEvent.change(screen.getByLabelText('Search this world'), { target: { value: text } });
  await act(async () => { await vi.advanceTimersByTimeAsync(300); });
}

it('searches after a short pause and links results that have a page', async () => {
  const search = vi.spyOn(api, 'searchWorld').mockResolvedValue(view);
  setup();
  await typeAndWait('storm');
  expect(search).toHaveBeenCalledTimes(1);
  expect(search.mock.calls[0].slice(0, 2)).toEqual(['w', 'storm']);
  const rows = screen.getAllByTestId('search-result');
  expect(rows.map(r => r.textContent)).toEqual(['Ace StormWrestler · Reno, NV', 'Storm FrontStable · Night Fight']);
  expect(rows[0].getAttribute('href')).toBe('/wrestlers/a');
  expect(rows[1].getAttribute('href')).toBeNull();
});

it('waits for two letters and says when nothing matches', async () => {
  const search = vi.spyOn(api, 'searchWorld').mockResolvedValue({ ...view, query: 'zz', results: [] });
  setup();
  await typeAndWait('z');
  expect(search).not.toHaveBeenCalled();
  await typeAndWait('zz');
  expect(screen.getByText('Nothing matches "zz".')).toBeDefined();
});

it('focuses the box when you press slash outside a field, and Escape clears it', async () => {
  vi.spyOn(api, 'searchWorld').mockResolvedValue(view);
  setup();
  const input = screen.getByLabelText('Search this world') as HTMLInputElement;
  fireEvent.keyDown(window, { key: '/' });
  expect(document.activeElement).toBe(input);
  await typeAndWait('storm');
  fireEvent.keyDown(input, { key: 'Escape' });
  expect(input.value).toBe('');
  expect(screen.queryAllByTestId('search-result')).toHaveLength(0);
});

it('shows press stories from the archive', async () => {
  vi.spyOn(api, 'searchWorld').mockResolvedValue({ ...view, results: [
    { kind: 'press', id: 'n1', label: 'Storm retains in a classic', detail: '2026-06-20 · Ringside', path: null },
  ] });
  setup();
  await typeAndWait('storm');
  expect(screen.getByTestId('search-result').textContent).toBe('Storm retains in a classicPress · 2026-06-20 · Ringside');
});
