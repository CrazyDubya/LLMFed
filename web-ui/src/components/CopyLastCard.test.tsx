// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import CopyLastCard from './CopyLastCard';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('copies, refreshes the card and lists what was skipped', async () => {
  vi.spyOn(api, 'copyLastCard').mockResolvedValue({
    show_id: 's', source_show_id: 'o', source_show: 'Last Week', source_date: '2026-01-25',
    copied: [{ label: 'A vs. B', note: null }, { label: 'C vs. E', note: 'booked without the title: gone' }],
    skipped: [{ label: 'C vs. D', reason: 'D is injured' }],
  });
  const onCopied = vi.fn();
  render(<CopyLastCard showId="s" onCopied={onCopied} />);
  fireEvent.click(screen.getByRole('button', { name: "Copy last week's card" }));
  expect(await screen.findByText('Copied 2 from Last Week (2026-01-25).')).toBeDefined();
  expect(screen.getByText('C vs. E: booked without the title: gone')).toBeDefined();
  expect(screen.getByRole('list', { name: 'Not copied' }).textContent).toBe('C vs. D: D is injured');
  expect(onCopied).toHaveBeenCalled();
});

it('shows why nothing could be copied', async () => {
  vi.spyOn(api, 'copyLastCard').mockRejectedValue(new Error('There is no earlier played show to copy.'));
  render(<CopyLastCard showId="s" onCopied={() => undefined} />);
  fireEvent.click(screen.getByRole('button', { name: "Copy last week's card" }));
  expect(await screen.findByText('There is no earlier played show to copy.')).toBeDefined();
});
