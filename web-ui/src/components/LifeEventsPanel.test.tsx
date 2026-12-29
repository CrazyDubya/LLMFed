// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type LifeEvents } from '../api/client';
import LifeEventsPanel from './LifeEventsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const quiet: LifeEvents = { federation_id: 'f', game_date: '2026-03-06', waiting: [], recent: [] };

it('offers the answers with what they cost, and shows how it landed', async () => {
  vi.spyOn(api, 'getLifeEvents').mockResolvedValue({
    ...quiet,
    waiting: [{
      id: 'e1', wrestler_id: 'ace', name: 'Ace', event_type: 'child_born', summary: 'Ace welcomed a new baby.',
      game_date: '2026-03-06', answer_by: '2026-03-16', in_confidence: true, good_news: true,
      responses: ['time_off', 'help', 'money', 'privacy'], help_cost: 5000, money_cost: 4000,
    }],
  });
  const answer = vi.spyOn(api, 'answerLifeEvent').mockResolvedValue({
    ...quiet, recent: [{ id: 'e1', name: 'Ace', outcome: 'You gave Ace $4,000. It was what they needed.', on: '2026-03-06' }],
  });
  render(<LifeEventsPanel federationId="f" />);
  expect(await screen.findByText('They told you in confidence. Answer by 2026-03-16.')).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: "Ace: Two weeks' pay ($4,000)" }));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('e1', 'money'));
  expect(await screen.findByText(/It was what they needed/)).toBeDefined();
});

it('stays out of the way on a quiet week', async () => {
  const load = vi.spyOn(api, 'getLifeEvents').mockResolvedValue(quiet);
  const { container } = render(<LifeEventsPanel federationId="f" />);
  await waitFor(() => expect(load).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});
