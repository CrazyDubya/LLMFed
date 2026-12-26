// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type PromoBattle } from '../api/client';
import PromoBattlePanel from './PromoBattlePanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const judged: PromoBattle = {
  id: 'b1', status: 'judged',
  challenger: { id: 'kid', name: 'Danny Burns' }, opponent: { id: 'ai', name: 'Ai Star' },
  challenger_promo: {
    id: 'p1', content: 'Ai Star, your time is up.', quality: 3.9, crowd_reaction: 'cheers',
    judge_score: 4.1, judge_reason: 'Strong: called out Ai Star by name.', judge_source: 'rules', written_by_player: true,
  },
  response_promo: {
    id: 'p2', content: 'Whatever, kid.', quality: 2.1, crowd_reaction: 'mild',
    judge_score: 1.9, judge_reason: 'Too short to land.', judge_source: 'rules', written_by_player: false,
  },
  challenger_score: 4.1, opponent_score: 1.9, winner_wrestler_id: 'kid',
  verdict: 'Danny Burns won the exchange with Ai Star.', effects: null,
  started_tick: 3, expires_tick: 10, game_date: '2026-04-01', you_can_answer: false,
};

function mockLists(battles: PromoBattle[]) {
  vi.spyOn(api, 'listWrestlers').mockResolvedValue([
    { id: 'kid', name: 'Danny Burns' }, { id: 'ai', name: 'Ai Star' }, { id: 'vega', name: 'Rico Vega' },
  ]);
  return vi.spyOn(api, 'listPromoBattles').mockResolvedValue({ answer_days: 7, sways_matches: false, battles });
}

it('shows each battle with both promos, the scores and the verdict', async () => {
  mockLists([judged]);
  renderWithQuery(<PromoBattlePanel worldId="w" speakers={[{ id: 'kid', name: 'Danny Burns' }]} />);
  expect(await screen.findByText('Danny Burns won the exchange with Ai Star.')).toBeDefined();
  expect(screen.getByText('Judge: Too short to land.')).toBeDefined();
  expect(screen.getByText(/words 4.1\/5/)).toBeDefined();
});

it('cuts a promo against a rival, never against your own wrestler', async () => {
  mockLists([]);
  const start = vi.spyOn(api, 'startPromoBattle').mockResolvedValue(judged);
  renderWithQuery(<PromoBattlePanel worldId="w" speakers={[{ id: 'kid', name: 'Danny Burns' }]} />);
  expect(await screen.findByText('No promo battles yet. Cut a promo at a rival to start one.')).toBeDefined();
  const rival = screen.getByLabelText('Rival') as HTMLSelectElement;
  await waitFor(() => expect(rival.options.length).toBe(3));
  expect(Array.from(rival.options).map(o => o.value)).not.toContain('kid');
  fireEvent.change(rival, { target: { value: 'vega' } });
  fireEvent.change(screen.getByLabelText('Your promo'), { target: { value: 'Rico Vega, I am coming.' } });
  fireEvent.click(screen.getByText('Cut the promo'));
  await waitFor(() => expect(start).toHaveBeenCalledWith('w', {
    challenger_wrestler_id: 'kid', opponent_wrestler_id: 'vega', content: 'Rico Vega, I am coming.',
  }));
});

it('lets you answer a battle aimed at your wrestler', async () => {
  const open: PromoBattle = {
    ...judged, id: 'b2', status: 'open', response_promo: null, verdict: null, winner_wrestler_id: null,
    you_can_answer: true,
  };
  mockLists([open]);
  const answer = vi.spyOn(api, 'answerPromoBattle').mockResolvedValue(judged);
  renderWithQuery(<PromoBattlePanel worldId="w" speakers={[{ id: 'ai', name: 'Ai Star' }]} />);
  const box = await screen.findByLabelText('Your answer for Ai Star');
  fireEvent.change(box, { target: { value: 'Big words, Danny.' } });
  fireEvent.click(screen.getByText('Answer'));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('w', 'b2', 'Big words, Danny.', undefined));
});
