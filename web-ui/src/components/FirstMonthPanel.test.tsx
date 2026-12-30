// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type FirstMonthView } from '../api/client';
import FirstMonthPanel from './FirstMonthPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const active: FirstMonthView = {
  status: 'active', started: '2026-01-01', ends: '2026-01-30', day: 3, days: 30,
  goals: [
    { key: 'book_show', label: 'Book a show', screen: 'shows', done: true },
    { key: 'sign', label: 'Sign a free agent', screen: 'freeagents', done: false },
  ],
  nudges: [
    { key: 'renewal', text: "Ace's deal ends 2026-01-20. You can talk renewal in Talent Offers.", screen: 'talent', urgent: true },
    { key: 'ppv', text: 'Spring Slam is on 2026-01-12. Build its card on the Shows screen.', screen: 'shows', urgent: false },
  ],
  coach: { text: "Ace's deal ends 2026-01-20. You can talk renewal in Talent Offers.", screen: 'talent' },
  scenario: { title: 'Turn a profit', goal: 'Have $60,000 in the bank', deadline: '2026-12-31' },
};

it('shows the coach line, the goals and the nudges, and opens screens', async () => {
  vi.spyOn(api, 'getFirstMonth').mockResolvedValue(active);
  const onOpen = vi.fn();
  renderWithQuery(<FirstMonthPanel worldId="w" onOpen={onOpen} />);
  expect((await screen.findByRole('status')).textContent).toContain("Ace's deal ends");
  expect(screen.getByText('Day 3 of 30 · 1 of 2 goals done')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Go to Talent Offers' }));
  expect(onOpen).toHaveBeenCalledWith('talent');
  fireEvent.click(screen.getByRole('button', { name: 'Sign a free agent' }));
  expect(onOpen).toHaveBeenCalledWith('freeagents');
  expect(screen.queryByRole('button', { name: 'Book a show' })).toBeNull();
  expect(screen.getAllByText(/Ace's deal ends/)).toHaveLength(1); // the coach line isn't repeated as a nudge
  expect(screen.getByText(/Spring Slam is on/)).toBeTruthy();
  expect(screen.getByText(/scenario goal still counts/)).toBeTruthy();
});

it('hides itself when dismissed or over', async () => {
  vi.spyOn(api, 'getFirstMonth').mockResolvedValue(active);
  const dismiss = vi.spyOn(api, 'dismissFirstMonth').mockResolvedValue({ ...active, status: 'dismissed' });
  renderWithQuery(<FirstMonthPanel worldId="w" onOpen={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Hide this' }));
  await waitFor(() => expect(dismiss).toHaveBeenCalledWith('w'));
  await waitFor(() => expect(screen.queryByText('Your first month')).toBeNull());
});

it('shows nothing once the month is done', async () => {
  const get = vi.spyOn(api, 'getFirstMonth').mockResolvedValue({ status: 'done' });
  const { container } = renderWithQuery(<FirstMonthPanel worldId="w" onOpen={vi.fn()} />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});

it('enforces minimum target size on goal and action buttons without placing underline on the button element', async () => {
  vi.spyOn(api, 'getFirstMonth').mockResolvedValue(active);
  renderWithQuery(<FirstMonthPanel worldId="w" onOpen={vi.fn()} />);

  const goalButton = await screen.findByRole('button', { name: 'Sign a free agent' });
  expect(goalButton.classList.contains('underline')).toBe(false);
  expect(goalButton.classList.contains('min-h-6')).toBe(true);
  expect(goalButton.classList.contains('min-w-6')).toBe(true);
  expect(goalButton.classList.contains('pointer-coarse:min-h-10')).toBe(true);
  const labelSpan = goalButton.querySelector('span');
  expect(labelSpan?.textContent).toBe('Sign a free agent');
  expect(labelSpan?.classList.contains('underline')).toBe(true);

  for (const name of ['Hide this', 'Go to Talent Offers', 'Open']) {
    const actionButton = screen.getByRole('button', { name });
    expect(actionButton.classList.contains('min-h-6')).toBe(true);
    expect(actionButton.classList.contains('pointer-coarse:min-h-10')).toBe(true);
  }
});
