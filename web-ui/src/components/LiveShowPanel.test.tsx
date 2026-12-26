// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type LiveShow } from '../api/client';
import LiveShowPanel from './LiveShowPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const base: LiveShow = {
  show_id: 's1', name: 'Fight Night', game_date: '2026-03-02', status: 'live', crowd: 62,
  segments: [
    {
      segment_id: 'g1', position: 1, type: 'match', title: 'Ace vs Bolt', status: 'done', rating: 3.4,
      crowd: 'pop', audible: null, reactions: { fire: 2 }, your_reaction: null, winner: 'Ace', finish: null,
      highlights: ['Ace hits a dive'], entrants: [{ wrestler_id: 'a', name: 'Ace' }, { wrestler_id: 'b', name: 'Bolt' }],
    },
    {
      segment_id: 'g2', position: 2, type: 'match', title: 'Cole vs Dax', status: 'next', rating: null,
      crowd: null, audible: null, reactions: {}, your_reaction: null,
      entrants: [{ wrestler_id: 'c', name: 'Cole' }, { wrestler_id: 'd', name: 'Dax' }],
    },
  ],
  audibles_left: 3, next_is_match: true, overall_rating: null, attendance: null, run_in_fee: 1500,
  change_finish_morale: 8, reactions: ['cheer', 'boo', 'fire', 'sleep'], you_run_it: true,
  bench: [{ wrestler_id: 'e', name: 'Eve' }],
};

it('stays hidden with no show tonight', async () => {
  vi.spyOn(api, 'getLiveTonight').mockResolvedValue({ shows: [] });
  const { container } = render(<LiveShowPanel worldId="w1" />);
  await waitFor(() => expect(api.getLiveTonight).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('runs the next segment and calls an audible', async () => {
  vi.spyOn(api, 'getLiveTonight').mockResolvedValue({
    shows: [{ show_id: 's1', name: 'Fight Night', game_date: '2026-03-02', status: 'live', yours: true }],
  });
  vi.spyOn(api, 'getLiveShow').mockResolvedValue(base);
  const audible = vi.spyOn(api, 'callAudible').mockResolvedValue({
    ...base, audibles_left: 2,
    segments: [base.segments[0], { ...base.segments[1], audible: 'Changed the finish: Dax goes over' }],
  });
  const next = vi.spyOn(api, 'runNextSegment').mockResolvedValue({ ...base, status: 'finished', overall_rating: 3.2, attendance: 4000 });
  render(<LiveShowPanel worldId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'LIVE · Fight Night' }));
  expect(await screen.findByText('Ace wins.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Dax goes over' }));
  await waitFor(() => expect(audible).toHaveBeenCalledWith('w1', 's1', { kind: 'change_finish', wrestler_id: 'd' }));
  expect(await screen.findByText('Audible called: Changed the finish: Dax goes over')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Run next segment' }));
  await waitFor(() => expect(next).toHaveBeenCalled());
  expect(await screen.findByText('Final: 3.2 stars, 4,000 fans')).toBeTruthy();
});

it('lets a watcher react', async () => {
  vi.spyOn(api, 'getLiveTonight').mockResolvedValue({
    shows: [{ show_id: 's1', name: 'Fight Night', game_date: '2026-03-02', status: 'live', yours: false }],
  });
  vi.spyOn(api, 'getLiveShow').mockResolvedValue({ ...base, you_run_it: false, bench: [] });
  const react = vi.spyOn(api, 'reactToSegment').mockResolvedValue({ ...base, you_run_it: false });
  render(<LiveShowPanel worldId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'LIVE · Fight Night' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Fire 2' }));
  await waitFor(() => expect(react).toHaveBeenCalledWith('w1', 's1', 'g1', 'fire'));
  expect(screen.queryByRole('button', { name: 'Run next segment' })).toBeNull();
});

it('renders waiting segments without opacity-60 and uses accessible primary CTA styling', async () => {
  vi.spyOn(api, 'getLiveTonight').mockResolvedValue({
    shows: [{ show_id: 's1', name: 'Fight Night', game_date: '2026-03-02', status: 'live', yours: true }],
  });
  vi.spyOn(api, 'getLiveShow').mockResolvedValue({
    ...base,
    segments: [
      ...base.segments,
      {
        segment_id: 'g3', position: 3, type: 'match', title: 'Eve vs Faye', status: 'waiting', rating: null,
        crowd: null, audible: null, reactions: {}, your_reaction: null,
        entrants: [{ wrestler_id: 'e', name: 'Eve' }, { wrestler_id: 'f', name: 'Faye' }],
      },
    ],
  });
  render(<LiveShowPanel worldId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'LIVE · Fight Night' }));

  const cta = await screen.findByRole('button', { name: 'Run next segment' });
  expect(cta.className).toContain('bg-accent');
  expect(cta.className).toContain('text-white');
  expect(cta.className).not.toContain('text-black');

  const waitingTitle = screen.getByText('Eve vs Faye');
  expect(waitingTitle.className).toContain('text-gray-500');
  expect(waitingTitle.closest('li')?.className).not.toContain('opacity-60');
});

it('changes the running order and stretches a match', async () => {
  vi.spyOn(api, 'getLiveTonight').mockResolvedValue({
    shows: [{ show_id: 's1', name: 'Fight Night', game_date: '2026-03-02', status: 'live', yours: true }],
  });
  vi.spyOn(api, 'getLiveShow').mockResolvedValue({ ...base, can_swap: true });
  const audible = vi.spyOn(api, 'callAudible').mockResolvedValue({ ...base, can_swap: false, next_called: true });
  render(<LiveShowPanel worldId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'LIVE · Fight Night' }));
  fireEvent.change(await screen.findByLabelText('Cut to a promo:'), { target: { value: 'e' } });
  fireEvent.click(screen.getByRole('button', { name: 'Hand over the microphone' }));
  await waitFor(() => expect(audible).toHaveBeenCalledWith('w1', 's1', { kind: 'cut_to_promo', wrestler_id: 'e' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Give them more time' })).toBeNull());
  expect(screen.queryByRole('button', { name: 'Run the one after next first' })).toBeNull();
});

it('stops for the promoter when something goes wrong', async () => {
  const trouble = {
    kind: 'lights' as const, line: 'The lights have gone out.', answer: null, result: null, segment_id: 'g2',
    options: [{ key: 'wait', label: 'Wait for the power', detail: 'Free, but the crowd goes cold.' }],
  };
  vi.spyOn(api, 'getLiveTonight').mockResolvedValue({
    shows: [{ show_id: 's1', name: 'Fight Night', game_date: '2026-03-02', status: 'live', yours: true }],
  });
  vi.spyOn(api, 'getLiveShow').mockResolvedValue({ ...base, trouble });
  const answer = vi.spyOn(api, 'answerTrouble').mockResolvedValue({
    ...base, trouble: { ...trouble, answer: 'wait', result: 'Twenty minutes in the dark.' },
  });
  render(<LiveShowPanel worldId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'LIVE · Fight Night' }));
  const run = await screen.findByRole('button', { name: 'Run next segment' });
  expect((run as HTMLButtonElement).disabled).toBe(true);
  expect(screen.queryByText(/Call an audible/)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /Wait for the power/ }));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('w1', 's1', 'wait'));
  expect(await screen.findByText('The lights have gone out. Twenty minutes in the dark.')).toBeTruthy();
  expect((run as HTMLButtonElement).disabled).toBe(false);
});
