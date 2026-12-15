// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type AwayDigest } from '../api/client';
import AwayDigestPanel from './AwayDigestPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const empty = { lines: [], more: 0 };

const digest = (over: Partial<AwayDigest> = {}): AwayDigest => ({
  world_id: 'w', days_away: 3, since_date: '2026-01-01', until_date: '2026-01-04',
  since_tick: 0, until_tick: 3, opener: '3 days went by while you were away.', written_by_ai: false,
  sections: {
    results: { lines: ['Guest Weekly on 2026-01-03, 3.4 stars, 4,200 fans.'], more: 0 },
    lost: empty,
    waiting: { lines: ['1 Locker Room request waiting for your answer.'], more: 2 },
    rivals: empty,
  },
  ...over,
});

it('shows what changed, then hides once you have got it', async () => {
  vi.spyOn(api, 'getAwayDigest').mockResolvedValue(digest());
  const seen = vi.spyOn(api, 'markDigestSeen').mockResolvedValue(undefined);
  render(<AwayDigestPanel worldId="w" kind="promoter" />);

  expect(await screen.findByText('3 days went by while you were away.')).toBeDefined();
  expect(screen.getByText('Your shows')).toBeDefined();
  expect(screen.getByText('and 2 more')).toBeDefined();
  expect(screen.queryByText('What you lost')).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: 'Got it' }));
  expect(seen).toHaveBeenCalledWith('w');
  await waitFor(() => expect(screen.queryByText('While you were away')).toBeNull());
});

it('calls them matches for a wrestler', async () => {
  vi.spyOn(api, 'getAwayDigest').mockResolvedValue(digest());
  render(<AwayDigestPanel worldId="w" kind="wrestler" />);
  expect(await screen.findByText('Your matches')).toBeDefined();
});

it('shows nothing when you are caught up', async () => {
  const get = vi.spyOn(api, 'getAwayDigest').mockResolvedValue(digest({ days_away: 0 }));
  const { container } = render(<AwayDigestPanel worldId="w" kind="promoter" />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('lists what autopilot did in your name', async () => {
  const base = digest();
  vi.spyOn(api, 'getAwayDigest').mockResolvedValue(digest({
    sections: { ...base.sections, done_for_you: { lines: ['Booked Guest Weekly (2026-01-03): 5 segments from Draft my card'], more: 0 } },
  }));
  render(<AwayDigestPanel worldId="w" kind="promoter" />);
  expect(await screen.findByText('Done for you')).toBeDefined();
  expect(screen.getByText('Booked Guest Weekly (2026-01-03): 5 segments from Draft my card')).toBeDefined();
});
