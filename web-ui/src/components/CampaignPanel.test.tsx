// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Campaign } from '../api/client';
import CampaignPanel from './CampaignPanel';

const setGame = vi.fn();
vi.mock('../context/GameContext', () => ({ useGame: () => ({ setGame }) }));

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const base: Campaign = { chapter: 1, chapters: 5, status: 'won', complete: false, past: [], brought: {},
  next: { chapter: 2, title: 'Chapter 2: One name', pitch: 'Find a star.', goal: 'Reach 70', weeks: 26, retry: false },
  can_continue: true, next_world_id: null, pick: 1,
  followers: [{ id: 'a', name: 'Ana', popularity: 60, morale: 90 }, { id: 'b', name: 'Bo', popularity: 40, morale: 80 }] };
const show = () => render(<MemoryRouter><CampaignPanel worldId="w1" /></MemoryRouter>);

it('takes the wrestlers you pick into the next chapter', async () => {
  vi.spyOn(api, 'getCampaign').mockResolvedValue({ campaign: base });
  const go = vi.spyOn(api, 'continueCampaign').mockResolvedValue({ id: 'p', world_id: 'w2', player_type: 'promoter' } as Awaited<ReturnType<typeof api.continueCampaign>>);
  show();
  fireEvent.click(await screen.findByLabelText(/Ana/));
  fireEvent.click(screen.getByLabelText(/Bo/));
  expect((screen.getByLabelText(/Ana/) as HTMLInputElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Open the next chapter' }));
  await waitFor(() => expect(go).toHaveBeenCalledWith('w1', ['b']));
  await waitFor(() => expect(setGame).toHaveBeenCalledWith('w2', expect.anything()));
});

it('stays quiet outside a campaign and says when it is over', async () => {
  vi.spyOn(api, 'getCampaign').mockResolvedValueOnce({ campaign: null });
  const { container } = show();
  await waitFor(() => expect(container.textContent).toBe(''));
  cleanup();
  vi.spyOn(api, 'getCampaign').mockResolvedValue({ campaign: { ...base, chapter: 5, complete: true, next: null, can_continue: false } });
  show();
  expect(await screen.findByText(/That's the whole story/)).toBeDefined();
});
