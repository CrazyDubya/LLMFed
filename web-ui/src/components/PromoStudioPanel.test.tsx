// @vitest-environment jsdom
import { renderWithQuery as render } from '../test/query';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CareerHubPromoEvent, type CareerHubStoryline } from '../api/client';
import PromoStudioPanel from './PromoStudioPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const storylines: CareerHubStoryline[] = [
  {
    id: 'sl-1',
    name: 'Blood Feud',
    storyline_type: 'feud',
    status: 'active',
    heat: 74,
    rivals: [{ id: 'graves', name: 'Damian Graves' }],
  },
  {
    id: 'sl-2',
    name: 'Title Contender Race',
    storyline_type: 'feud',
    status: 'active',
    heat: 52,
    rivals: [{ id: 'mercer', name: 'Cole Mercer' }],
  },
];

const recentPromos: CareerHubPromoEvent[] = [
  {
    id: 101,
    game_date: '2026-04-09',
    description: 'Marcus Vance cuts a promo (quality: 82, pop +4)',
  },
];

it('submits a solo promo with rival target and direction and displays recent promo outcome', async () => {
  const submit = vi.spyOn(api, 'submitAction').mockResolvedValue({
    id: 'act-1',
    action_type: 'cut_promo',
    action_data: {},
    status: 'pending',
    result: null,
    submitted_at: '2026-04-12T00:00:00Z',
    processed_at: null,
  });
  const onSubmitted = vi.fn();

  render(
    <PromoStudioPanel
      worldId="w1"
      wrestlerId="vance"
      wrestlerName="Marcus Vance"
      dayKey="2026-04-12"
      storylines={storylines}
      recentPromos={recentPromos}
      onActionSubmitted={onSubmitted}
    />,
  );

  expect(screen.getByText(/2026-04-09/)).toBeDefined();
  expect(screen.getByText(/quality: 82, pop \+4/)).toBeDefined();

  fireEvent.change(screen.getByLabelText('Target Rival (optional)'), { target: { value: 'graves' } });
  fireEvent.change(screen.getByLabelText('Promo Direction'), {
    target: { value: 'Promise to steal the show at Spring Reckoning' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Cut Solo Promo' }));

  await waitFor(() =>
    expect(submit).toHaveBeenCalledWith('w1', 'cut_promo', {
      wrestler_id: 'vance',
      target_wrestler_id: 'graves',
      direction: 'Promise to steal the show at Spring Reckoning',
    }),
  );
  expect(onSubmitted).toHaveBeenCalledTimes(1);
  expect(await screen.findByText(/Solo promo queued/)).toBeDefined();
});

it('omits target_wrestler_id when cutting a general crowd promo', async () => {
  const submit = vi.spyOn(api, 'submitAction').mockResolvedValue({
    id: 'act-2',
    action_type: 'cut_promo',
    action_data: {},
    status: 'pending',
    result: null,
    submitted_at: '2026-04-12T00:00:00Z',
    processed_at: null,
  });

  render(
    <PromoStudioPanel
      worldId="w1"
      wrestlerId="vance"
      wrestlerName="Marcus Vance"
      storylines={storylines}
      recentPromos={[]}
    />,
  );

  fireEvent.change(screen.getByLabelText('Promo Direction'), { target: { value: 'Fire up the crowd' } });
  fireEvent.click(screen.getByRole('button', { name: 'Cut Solo Promo' }));

  await waitFor(() =>
    expect(submit).toHaveBeenCalledWith('w1', 'cut_promo', {
      wrestler_id: 'vance',
      direction: 'Fire up the crowd',
    }),
  );
});

it('switches between Solo Promo and Promo Battle tabs in one unified card', async () => {
  vi.spyOn(api, 'listPromoBattles').mockResolvedValue({ answer_days: 7, sways_matches: false, battles: [] });
  vi.spyOn(api, 'listWrestlers').mockResolvedValue([
    { id: 'vance', name: 'Marcus Vance' },
    { id: 'graves', name: 'Damian Graves' },
  ]);

  render(
    <PromoStudioPanel
      worldId="w1"
      wrestlerId="vance"
      wrestlerName="Marcus Vance"
      storylines={storylines}
      recentPromos={[]}
    />,
  );

  const soloTab = screen.getByRole('tab', { name: 'Solo Promo' });
  const battleTab = screen.getByRole('tab', { name: 'Promo Battle' });
  expect(soloTab.getAttribute('aria-selected')).toBe('true');
  expect(battleTab.getAttribute('aria-selected')).toBe('false');

  fireEvent.click(battleTab);
  expect(battleTab.getAttribute('aria-selected')).toBe('true');
  expect(soloTab.getAttribute('aria-selected')).toBe('false');
  expect(await screen.findByText(/No promo battles yet/)).toBeDefined();

  fireEvent.click(soloTab);
  expect(screen.getByRole('button', { name: 'Cut Solo Promo' })).toBeDefined();
});
