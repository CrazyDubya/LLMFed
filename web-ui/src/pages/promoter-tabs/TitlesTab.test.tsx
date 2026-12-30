// @vitest-environment jsdom
import { renderWithQuery as render } from '../../test/query';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { PromoterChampionship } from '../../hooks/usePromoterData';
import TitlesTab from './TitlesTab';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const ROSTER = [
  { id: 'w1', name: 'Marcus Vance', gender: 'male', alignment: 'heel', popularity: 85, wins: 12, losses: 3, draws: 0, condition: 100, is_injured: false, is_npc: true },
  { id: 'w2', name: 'Viktor Kaine', gender: 'male', alignment: 'heel', popularity: 82, wins: 11, losses: 4, draws: 0, condition: 100, is_injured: false, is_npc: true },
  { id: 'w3', name: 'Jax Mercer', gender: 'male', alignment: 'face', popularity: 80, wins: 10, losses: 2, draws: 0, condition: 100, is_injured: false, is_npc: true },
  { id: 'w4', name: 'Toby Cruz', gender: 'male', alignment: 'face', popularity: 78, wins: 9, losses: 3, draws: 0, condition: 100, is_injured: false, is_npc: true },
];

const CHAMPS: PromoterChampionship[] = [
  {
    id: 'c-world',
    name: 'World Heavyweight Championship',
    division: 'mens',
    is_tag_team: false,
    prestige: 95,
    defenses: 4,
    current_holder_id: 'w1',
    current_holder2_id: null,
    current_holder_team_id: null,
    holderName: 'Marcus Vance',
    holder2Name: null,
    holderTeamName: null,
  },
  {
    id: 'c-tag',
    name: 'World Tag Team Championship',
    division: 'open',
    is_tag_team: true,
    prestige: 88,
    defenses: 2,
    current_holder_id: 'w1',
    current_holder2_id: 'w2',
    current_holder_team_id: 'team-1',
    holderName: 'Marcus Vance',
    holder2Name: 'Viktor Kaine',
    holderTeamName: 'Iron Curtain',
  },
];

const TEAMS = [
  {
    id: 'team-1',
    federation_id: 'fed-1',
    name: 'Iron Curtain',
    wrestler1_id: 'w1',
    wrestler2_id: 'w2',
    wrestler1_name: 'Marcus Vance',
    wrestler2_name: 'Viktor Kaine',
    team_chemistry: 88,
    team_finisher_name: 'Total Collapse',
    wins: 14,
    losses: 2,
    is_active: true,
  },
  {
    id: 'team-2',
    federation_id: 'fed-1',
    name: 'Neon Express',
    wrestler1_id: 'w3',
    wrestler2_id: 'w4',
    wrestler1_name: 'Jax Mercer',
    wrestler2_name: 'Toby Cruz',
    team_chemistry: 82,
    team_finisher_name: 'Lightspeed',
    wins: 10,
    losses: 3,
    is_active: true,
  },
];

function stubFetch(calls: Array<{ method: string; url: string; body?: unknown }>) {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method || 'GET';
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
    calls.push({ method, url, body });
    if (url.includes('/tag-teams') && method === 'GET') {
      return Response.json(TEAMS);
    }
    if (url.includes('/briefcases')) {
      return Response.json([]);
    }
    if (url.includes('/history')) {
      return Response.json([]);
    }
    return Response.json({ ok: true });
  }));
}

it('selects a tag title, shows co-champions and contenders, and supports vacate and custom co-champion award', async () => {
  const calls: Array<{ method: string; url: string; body?: unknown }> = [];
  const onChanged = vi.fn(async () => {});
  stubFetch(calls);

  render(
    <TitlesTab
      federationId="fed-1"
      championships={CHAMPS}
      roster={ROSTER}
      dayKey="2026-03-01"
      onChanged={onChanged}
    />,
  );

  // Wait for tag teams to load
  expect(await screen.findByText('Iron Curtain')).toBeTruthy();

  // Select the World Tag Team Championship row
  fireEvent.click(screen.getByText('World Tag Team Championship'));

  // Drawer displays the tag contenders section (Neon Express)
  expect(screen.getByText('Tag Contenders')).toBeTruthy();
  expect(screen.getAllByText('Neon Express').length).toBeGreaterThanOrEqual(1);

  // Vacate flow with confirmation
  fireEvent.click(screen.getByRole('button', { name: 'Vacate Title' }));
  fireEvent.click(screen.getByRole('button', { name: 'Confirm Vacate' }));
  await waitFor(() => {
    expect(calls.some(c => c.method === 'POST' && c.url.includes('/championships/c-tag/vacate'))).toBe(true);
  });

  // Switch Award mode to Custom Co-Champions and submit
  fireEvent.click(screen.getByRole('button', { name: 'Custom Co-Champions' }));
  fireEvent.click(screen.getByRole('button', { name: 'Award Tag Title' }));
  await waitFor(() => {
    const awardCall = calls.find(c => c.method === 'POST' && c.url.includes('/championships/c-tag/award'));
    expect(awardCall).toBeTruthy();
    expect(awardCall?.body).toEqual({ wrestler_id: 'w1', wrestler2_id: 'w2' });
  });
});

it('awards a tag title to a registered tag team', async () => {
  const calls: Array<{ method: string; url: string; body?: unknown }> = [];
  stubFetch(calls);

  render(
    <TitlesTab
      federationId="fed-1"
      championships={CHAMPS}
      roster={ROSTER}
      dayKey="2026-03-01"
      onChanged={async () => {}}
    />,
  );

  expect(await screen.findByText('Iron Curtain')).toBeTruthy();
  fireEvent.click(screen.getByText('World Tag Team Championship'));
  fireEvent.click(screen.getByRole('button', { name: 'Award Tag Title' }));

  await waitFor(() => {
    const awardCall = calls.find(c => c.method === 'POST' && c.url.includes('/championships/c-tag/award'));
    expect(awardCall?.body).toEqual({ tag_team_id: 'team-1' });
  });
});
