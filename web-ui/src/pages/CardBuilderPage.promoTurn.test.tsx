// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function renderCardBuilder() {
  const post = vi.fn();
  const responses: Record<string, unknown> = {
    '/game/auth/me': { id: 'user', username: 'promoter' },
    '/game/shows/show/card': { show: { name: 'Test Show', federation_id: 'fed' }, segments: [] },
    '/game/federations/fed/roster': [
      { id: 'player', name: 'Player', is_npc: false, alignment: 'face' },
      { id: 'npc', name: 'Rex', is_npc: true, alignment: 'heel' },
    ],
    '/game/federations/fed/championships': [],
  };
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    if (options.method === 'POST' && path.startsWith('/game/shows/show/promos?')) {
      post(Object.fromEntries(new URLSearchParams(path.split('?')[1])));
    }
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);
  return post;
}

it('books the selected NPC turn and excludes player wrestlers and the current alignment', async () => {
  const post = renderCardBuilder();
  fireEvent.click(await screen.findByRole('button', { name: '+ Add Promo Segment' }));
  fireEvent.change(screen.getByDisplayValue('Select wrestler...'), { target: { value: 'player' } });
  const turn = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Booked promo turn (NPCs only)' });
  expect(turn.disabled).toBe(true);
  fireEvent.change(screen.getByDisplayValue('No target'), { target: { value: 'npc' } });
  expect(within(turn).queryByRole('option', { name: 'Rex turns heel' })).toBeNull();
  fireEvent.change(turn, { target: { value: within(turn).getByRole<HTMLOptionElement>('option', {
    name: 'Rex turns face',
  }).value } });
  fireEvent.click(screen.getByRole('button', { name: 'Book Promo' }));
  expect(post).toHaveBeenCalledWith({
    wrestler_id: 'player', target_wrestler_id: 'npc',
    turn_wrestler_id: 'npc', turn_alignment: 'face',
  });
  await screen.findByRole('button', { name: '+ Add Promo Segment' });
});

it('preserves a booked speaker turn when adding a target', async () => {
  const post = renderCardBuilder();
  fireEvent.click(await screen.findByRole('button', { name: '+ Add Promo Segment' }));
  fireEvent.change(screen.getByDisplayValue('Select wrestler...'), { target: { value: 'npc' } });
  const turn = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Booked promo turn (NPCs only)' });
  fireEvent.change(turn, { target: { value: within(turn).getByRole<HTMLOptionElement>('option', {
    name: 'Rex turns face',
  }).value } });
  fireEvent.change(screen.getByDisplayValue('No target'), { target: { value: 'player' } });
  fireEvent.click(screen.getByRole('button', { name: 'Book Promo' }));
  await screen.findByRole('button', { name: '+ Add Promo Segment' });
  expect(post).toHaveBeenCalledWith({
    wrestler_id: 'npc', target_wrestler_id: 'player',
    turn_wrestler_id: 'npc', turn_alignment: 'face',
  });
});
