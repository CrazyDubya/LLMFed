// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { DreamMatch, DreamMatchesView, DreamRoster } from '../api/client';
import DreamMatchDrawer from './DreamMatchDrawer';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const view: DreamMatchesView = {
  formats: [{ key: 'singles', label: 'Singles', size: 2 }, { key: 'tag_team', label: 'Tag team', size: 4 }],
  sources: [
    { world_id: 'w1', name: 'Main', game_date: '2026-03-01', this_world: true, source: 'world:w1',
      checkpoints: [{ source: 'snapshot:s1', snapshot_id: 's1', name: 'Before the draft', game_date: '2026-01-01' }] },
    { world_id: 'w2', name: 'Branch', game_date: '2029-06-01', this_world: false, source: 'world:w2', checkpoints: [] },
  ],
  history: [],
};

const roster: DreamRoster = {
  source: 'world:w1', label: 'Main now', as_of: '2026-03-01',
  wrestlers: [{ id: 'ace', name: 'Ace', gender: 'male', is_active: true },
    { id: 'brick', name: 'Brick', gender: 'male', is_active: true }],
};

const match: DreamMatch = {
  id: 'd1', world_id: 'w1', game_date: '2026-03-01', match_type: 'singles', label: 'Singles',
  entrants: [
    { key: 'e1', name: 'Ace', label: 'Main now', source: 'world:w1', world_id: 'w1', snapshot_id: null,
      wrestler_id: 'ace', as_of: '2026-03-01', team: null },
    { key: 'e2', name: 'Brick', label: 'Main now', source: 'world:w1', world_id: 'w1', snapshot_id: null,
      wrestler_id: 'brick', as_of: '2026-03-01', team: null },
  ],
  winner_keys: ['e2'], finish_type: 'pinfall', finish_description: null, match_rating: 3.75, duration_minutes: 14,
  result: 'Brick won by pinfall.', order: null, created_at: null,
  spots: [{ tick: 14, attacker: 'e2', defender: 'e1', move: 'Brickbuster', description: '', is_finish: true,
    is_near_fall: false, is_finisher: true }],
};

function stubFetch() {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    let body: unknown = view;
    if (url.includes('/roster')) body = roster;
    else if (init?.method === 'POST') body = match;
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

it('books two wrestlers and shows how it went', async () => {
  const calls = stubFetch();
  render(<DreamMatchDrawer worldId="w1" onClose={() => {}} />);
  await waitFor(() => expect(screen.getAllByRole('option', { name: 'Ace' }).length).toBe(2));
  expect(screen.getAllByRole('option', { name: 'Checkpoint: Before the draft (2026-01-01)' }).length).toBe(2);
  fireEvent.change(screen.getByLabelText('Wrestler 1'), { target: { value: 'ace' } });
  fireEvent.change(screen.getByLabelText('Wrestler 2'), { target: { value: 'brick' } });
  fireEvent.click(screen.getByRole('button', { name: 'Ring the bell' }));
  expect(await screen.findByText('Brick won by pinfall. 3.8★')).toBeTruthy();
  expect(screen.getAllByText('Ace vs. Brick').length).toBeGreaterThan(0);
  expect(screen.getByText('Brick hits Brickbuster on Ace')).toBeTruthy();
  const post = calls.find(c => c.init?.method === 'POST');
  expect(JSON.parse(String(post?.init?.body))).toEqual({
    match_type: 'singles',
    entrants: [{ source: 'world:w1', wrestler_id: 'ace' }, { source: 'world:w1', wrestler_id: 'brick' }],
  });
});

it('a tag match asks for four', async () => {
  stubFetch();
  render(<DreamMatchDrawer worldId="w1" onClose={() => {}} />);
  await screen.findByLabelText('Match');
  fireEvent.change(screen.getByLabelText('Match'), { target: { value: 'tag_team' } });
  expect(screen.getByText('Team 2, wrestler 2')).toBeTruthy();
  expect((screen.getByRole('button', { name: 'Ring the bell' }) as HTMLButtonElement).disabled).toBe(true);
});
