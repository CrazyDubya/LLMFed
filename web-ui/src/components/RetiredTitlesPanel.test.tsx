// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import RetiredTitlesPanel from './RetiredTitlesPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('lists retired titles and brings one back', async () => {
  vi.spyOn(api, 'getRetiredTitles').mockResolvedValue({ federation_id: 'f', titles: [
    { championship_id: 'tv', name: 'Television Title', retired_on: '2026-06-01', prestige: 60, reigns: 3,
      last_champion: 'Ace' },
  ] });
  const revive = vi.spyOn(api, 'reviveTitle').mockResolvedValue({ championship_id: 'tv', name: 'Television Title',
    revived_on: '2026-07-01', retired_on: '2026-06-01' });
  const onRevived = vi.fn();
  render(<RetiredTitlesPanel federationId="f" onRevived={onRevived} />);
  const row = await screen.findByTestId('retired-title');
  expect(row.textContent).toContain('Television Title · retired 2026-06-01 · last champion Ace · 3 reigns');
  fireEvent.click(screen.getByRole('button', { name: 'Bring back' }));
  await waitFor(() => expect(revive).toHaveBeenCalledWith('f', 'tv'));
  await waitFor(() => expect(onRevived).toHaveBeenCalled());
  expect(screen.queryByTestId('retired-title')).toBeNull();
});

it('shows why a title could not come back', async () => {
  vi.spyOn(api, 'getRetiredTitles').mockResolvedValue({ federation_id: 'f', titles: [
    { championship_id: 'tv', name: 'TV', retired_on: '2026-06-01', prestige: 60, reigns: 1, last_champion: null },
  ] });
  vi.spyOn(api, 'reviveTitle').mockRejectedValue(new Error('Your promotion already has an active title called TV.'));
  render(<RetiredTitlesPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Bring back' }));
  expect((await screen.findByRole('alert')).textContent).toContain('already has an active title');
});
