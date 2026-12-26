// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type SeasonSkip, type SeasonSkips } from '../api/client';
import SeasonSkipPanel from './SeasonSkipPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const skip = (part: Partial<SeasonSkip> = {}): SeasonSkip => ({
  id: 's1', status: 'proposed', seasons: 3, from_date: '2026-06-01', until_date: '2029-01-01', days_total: 945, days_done: 0,
  proposed_by: 'Ann Wrestling', yours: false, paused: false, you_agreed: false, waiting_for: ['Bob Wrestling'],
  stop_reason: null, stop_detail: null, chapters: [], ...part,
});
const view = (part: Partial<SeasonSkips> = {}): SeasonSkips => ({
  today: '2026-06-01', can_propose: true, shared: false, max_seasons: 10, stops: { broke: 'We run out of money' },
  rhythm: null, current: null, last: null, ...part,
});

it('proposes a skip with what stops it and a rhythm', async () => {
  vi.spyOn(api, 'getSeasonSkips').mockResolvedValue(view());
  const propose = vi.spyOn(api, 'proposeSeasonSkip').mockResolvedValue(view({
    can_propose: false, current: skip({ status: 'running', days_done: 5, waiting_for: [] }) }));
  render(<SeasonSkipPanel worldId="w" />);
  fireEvent.change(await screen.findByLabelText('Seasons to skip'), { target: { value: '3' } });
  fireEvent.change(screen.getByLabelText('Then keep a rhythm'), { target: { value: '1' } });
  fireEvent.click(screen.getByRole('checkbox', { name: 'We run out of money' }));
  fireEvent.click(screen.getByRole('button', { name: 'Skip to 2029' }));
  expect(await screen.findByText(/Day 5 of 945, back on 2029-01-01/)).toBeDefined();
  expect(propose).toHaveBeenCalledWith('w', { seasons: 3, stop_on: ['broke'], play_between: 1 });
  expect(screen.queryByLabelText('Seasons to skip')).toBeNull();
});

it('asks for your yes in a shared world', async () => {
  vi.spyOn(api, 'getSeasonSkips').mockResolvedValue(view({ shared: true, can_propose: false, current: skip() }));
  const answer = vi.spyOn(api, 'answerSeasonSkip').mockResolvedValue(view({ shared: true }));
  render(<SeasonSkipPanel worldId="w" />);
  expect(await screen.findByText(/Ann Wrestling proposed skipping 3 seasons/)).toBeDefined();
  fireEvent.click(screen.getByRole('checkbox', { name: 'We run out of money' }));
  fireEvent.click(screen.getByRole('button', { name: 'Agree' }));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('w', 's1', 'agree', ['broke']));
});

it('offers to carry on when the server dropped it', async () => {
  vi.spyOn(api, 'getSeasonSkips').mockResolvedValue(view({ can_propose: false, current: skip({ status: 'running', paused: true }) }));
  const answer = vi.spyOn(api, 'answerSeasonSkip').mockRejectedValue(new Error('The world is already advancing.'));
  render(<SeasonSkipPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Carry on' }));
  expect((await screen.findByRole('alert')).textContent).toBe('The world is already advancing.');
  expect(answer.mock.calls[0].slice(0, 3)).toEqual(['w', 's1', 'resume']);
});

it('catches you up season by season, and says why it stopped', async () => {
  vi.spyOn(api, 'getSeasonSkips').mockResolvedValue(view({
    last: skip({
      status: 'stopped', stop_reason: "Ann Wrestling needs an owner's decision.", stop_detail: 'The money ran out.',
      chapters: [{
        year: 2026, start: '2026-06-02', end: '2026-12-31',
        public: { awards: ['Rising Star: Bo'], champions: [{ title: 'World Title', holder: null }],
          promotions: [{ federation_id: 'a', name: 'Ann Wrestling', prestige: 40, shows: 30, average_rating: 3.4 }] },
        yours: { budget: [50000, -2000], prestige: [20, 40], plan: 'Build for later', shows: 30, average_rating: 3.42,
          best_show: { name: 'Big Night', date: '2026-10-01', rating: 4.5 }, biggest_feud: 'Bad Blood', titles: ['Bo won the World Title on 2026-08-01.'],
          joined: ['Bo'], left: ['Cy'], decisions_made: 12,
          decisions: [{ date: '2026-06-02', headline: 'Signed Bo.', reason: 'Best for young talent.', outcome: 'Bo went 9-2.', source: 'guidance' }] },
      }],
    }),
  }));
  render(<SeasonSkipPanel worldId="w" />);
  const box = await screen.findByTestId('catch-up');
  for (const words of ['2026-06-01 to 2026-12-31', 'It stopped early.', 'The money ran out.', '$50,000 to -$2,000, 30 shows averaging 3.4 stars',
    'Joined: Bo.', 'Left: Cy.', 'Signed Bo.', 'Bo went 9-2.', 'of 12', 'Rising Star: Bo', 'World Title: vacant']) {
    expect(box.textContent).toContain(words);
  }
});
