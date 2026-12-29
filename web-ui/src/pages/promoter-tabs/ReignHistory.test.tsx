// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { ChampionshipReign } from '../../api/client';
import ReignHistory from './ReignHistory';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function openReignHistory(reign: Partial<ChampionshipReign> & {
  how_won?: string | null;
  how_lost?: string | null;
}) {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json([{
    id: 1,
    wrestler_id: 'wrestler',
    wrestler_name: 'Riley Storm',
    reign_start: '2026-01-01',
    reign_end: '2026-02-01',
    defenses: 1,
    ...reign,
  }])));
  render(<ReignHistory championshipId="world-title" titleName="World Championship" refreshKey="1" />);
  fireEvent.click(screen.getByRole('button', { name: 'Show reign history' }));
  return within(await screen.findByRole('listitem'));
}

it('shows how a reign was won and lost in matches', async () => {
  const reign = await openReignHistory({ how_won: 'pinfall', how_lost: 'count_out' });
  expect(reign.getByText('Won by: Pinfall')).toBeTruthy();
  expect(reign.getByText('Ended by: Count out')).toBeTruthy();
});

it('shows a recorded lifecycle reason even without a win reason', async () => {
  const reign = await openReignHistory({ how_won: null, how_lost: 'retired' });
  expect(reign.getByText('Ended by: Retired')).toBeTruthy();
  expect(reign.queryByText(/^Won by:/)).toBeNull();
});

it('does not show reason labels for a historical reign with null reasons', async () => {
  const reign = await openReignHistory({ how_won: null, how_lost: null });
  expect(reign.getByText('2026-01-01 – 2026-02-01 | 1 defense')).toBeTruthy();
  expect(reign.queryByText(/^(Won|Ended) by:/)).toBeNull();
});

it('keeps the current status and only shows the recorded win reason for an active reign', async () => {
  const reign = await openReignHistory({ how_won: 'submission', reign_end: null });
  expect(reign.getByText('Current')).toBeTruthy();
  expect(reign.getByText('2026-01-01 – present | 1 defense')).toBeTruthy();
  expect(reign.getByText('Won by: Submission')).toBeTruthy();
  expect(reign.queryByText(/^Ended by:/)).toBeNull();
});

it('displays tag team name and both co-champions for tag title reigns', async () => {
  const reign = await openReignHistory({
    wrestler_id: 'w1',
    wrestler_name: 'Marcus Vance',
    wrestler2_id: 'w2',
    wrestler2_name: 'Viktor Kaine',
    tag_team_id: 't1',
    tag_team_name: 'Iron Curtain',
    how_won: 'awarded',
  });
  expect(reign.getByText('Iron Curtain')).toBeTruthy();
  expect(reign.getByText(/Marcus Vance & Viktor Kaine/)).toBeTruthy();
});

