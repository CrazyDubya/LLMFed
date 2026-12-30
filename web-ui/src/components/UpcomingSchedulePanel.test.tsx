// @vitest-environment jsdom
import { renderWithQuery as render } from '../test/query';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CareerHubShow, type PlayMatchView } from '../api/client';
import UpcomingSchedulePanel from './UpcomingSchedulePanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const unbookedShows: CareerHubShow[] = [
  { id: 'sh-1', name: 'Friday Night Fury', show_type: 'weekly', game_date: '2026-04-17', is_booked: false, opponents: [] },
  { id: 'sh-2', name: 'Midweek Mayhem', show_type: 'house_show', game_date: '2026-04-21', is_booked: false, opponents: [] },
  { id: 'sh-3', name: 'Spring Reckoning', show_type: 'ppv', game_date: '2026-04-26', is_booked: false, opponents: [] },
];

it('shows upcoming shows with Unbooked badges and submits request_match on Ask for a match', async () => {
  vi.spyOn(api, 'getPlayMatch').mockResolvedValue({ match: null });
  const submit = vi.spyOn(api, 'submitAction').mockResolvedValue({
    id: 'act-req',
    action_type: 'request_match',
    action_data: {},
    status: 'pending',
    result: null,
    submitted_at: '2026-04-12T00:00:00Z',
    processed_at: null,
  });

  render(
    <UpcomingSchedulePanel
      worldId="w1"
      wrestlerId="vance"
      dayKey="2026-04-12"
      federationName="Ironclad Pro Wrestling"
      shows={unbookedShows}
      isSigned
    />,
  );

  expect(screen.getByText('Friday Night Fury')).toBeDefined();
  expect(screen.getByText('Spring Reckoning')).toBeDefined();
  expect(screen.getAllByText('Unbooked')).toHaveLength(3);

  fireEvent.click(screen.getByRole('button', { name: 'Ask for a match' }));
  await waitFor(() =>
    expect(submit).toHaveBeenCalledWith('w1', 'request_match', { wrestler_id: 'vance' }),
  );
  expect(await screen.findByText(/Match request submitted to Ironclad Pro Wrestling/)).toBeDefined();
});

it('shows Booked badge and renders PlayMatchPanel beat calls when booked', async () => {
  const bookedView: PlayMatchView = {
    match: { id: 'm-1', show: 'Spring Reckoning', date: '2026-04-26', opponents: ['Damian Graves'], stipulation: null },
    beats: [],
    done: false,
    edge: 0,
    crowd: 0,
    momentum: 0,
    stars: 0,
    beats_total: 5,
    next: {
      key: 'opening',
      title: 'The opening',
      text: 'The bell rings. How do you start?',
      calls: [{ key: 'lock_up', label: 'Lock up and out-wrestle them', chance: 65 }],
    },
  };
  vi.spyOn(api, 'getPlayMatch').mockResolvedValue(bookedView);

  const shows: CareerHubShow[] = [
    unbookedShows[0],
    {
      id: 'sh-3',
      name: 'Spring Reckoning',
      show_type: 'ppv',
      game_date: '2026-04-26',
      is_booked: true,
      match_id: 'm-1',
      opponents: ['Damian Graves'],
    },
  ];

  render(
    <UpcomingSchedulePanel
      worldId="w1"
      wrestlerId="vance"
      dayKey="2026-04-12"
      federationName="Ironclad Pro Wrestling"
      shows={shows}
      isSigned
    />,
  );

  expect(screen.getByText('Booked')).toBeDefined();
  expect(screen.getByText('Unbooked')).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Ask for a match' })).toBeNull();
  expect(await screen.findByText('Call your match')).toBeDefined();
  expect(screen.getByRole('button', { name: /Lock up and out-wrestle them/ })).toBeDefined();
});
