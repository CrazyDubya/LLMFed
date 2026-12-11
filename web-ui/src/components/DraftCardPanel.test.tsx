// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CardDraft } from '../api/client';
import DraftCardPanel from './DraftCardPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const draft: CardDraft = {
  show_id: 'show',
  builds_to: 'Spring Slam',
  left_out: [{ id: 'hawk', name: 'Hawk', why: 'Injured' }],
  segments: [
    {
      kind: 'match', reason: 'Dash asked for this match and you granted it.',
      participants: [{ id: 'dash', name: 'Dash' }, { id: 'echo', name: 'Echo' }],
      match_type: 'singles', stipulation: null, is_title_match: false, championship_id: null, championship_name: null,
      planned_winner_id: 'dash', planned_winner_name: 'Dash', planned_finish: 'pinfall', request_id: 'req',
    },
    { kind: 'promo', reason: 'Flint talks to the crowd between matches.', wrestler_id: 'flint', wrestler_name: 'Flint' },
    {
      kind: 'match', reason: 'Ace defends the Home Title.',
      participants: [{ id: 'ace', name: 'Ace' }, { id: 'blaze', name: 'Blaze' }],
      match_type: 'singles', stipulation: null, is_title_match: true, championship_id: 'belt',
      championship_name: 'Home Title', planned_winner_id: 'ace', planned_winner_name: 'Ace', planned_finish: 'pinfall',
      request_id: null,
    },
  ],
};

it('shows each drafted segment with why it is there and who is left off', async () => {
  vi.spyOn(api, 'draftCard').mockResolvedValue(draft);
  render(<DraftCardPanel showId="show" onBooked={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: 'Draft my card' }));

  expect(await screen.findByText('Drafted card, building to Spring Slam')).toBeDefined();
  expect(screen.getByText('Dash vs Echo')).toBeDefined();
  expect(screen.getByText('Dash asked for this match and you granted it.')).toBeDefined();
  expect(screen.getByText('Singles · Home Title · Winner: Ace')).toBeDefined();
  expect(screen.getByText('Promo: Flint')).toBeDefined();
  expect(screen.getByText('Left off: Hawk (injured)')).toBeDefined();
});

it('books only the rows that are kept', async () => {
  vi.spyOn(api, 'draftCard').mockResolvedValue(draft);
  const card = { show: { id: 'show' }, segments: [] };
  const book = vi.spyOn(api, 'bookCardDraft').mockResolvedValue(card);
  const onBooked = vi.fn();
  render(<DraftCardPanel showId="show" onBooked={onBooked} />);
  fireEvent.click(screen.getByRole('button', { name: 'Draft my card' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Drop Promo: Flint' }));
  fireEvent.click(screen.getByRole('button', { name: 'Book this card' }));

  await waitFor(() => expect(onBooked).toHaveBeenCalledWith(card));
  expect(book).toHaveBeenCalledWith('show', [
    {
      kind: 'match', participant_ids: ['dash', 'echo'], match_type: 'singles', stipulation: null,
      is_title_match: false, championship_id: null, planned_winner_id: 'dash', planned_finish: 'pinfall',
      request_id: 'req',
    },
    {
      kind: 'match', participant_ids: ['ace', 'blaze'], match_type: 'singles', stipulation: null,
      is_title_match: true, championship_id: 'belt', planned_winner_id: 'ace', planned_finish: 'pinfall',
      request_id: null,
    },
  ]);
});

it('shows why a draft could not be made and lets you discard one', async () => {
  vi.spyOn(api, 'draftCard')
    .mockRejectedValueOnce(new Error('Draft my card works on an empty card. Remove what is booked first.'))
    .mockResolvedValueOnce(draft);
  render(<DraftCardPanel showId="show" onBooked={() => {}} />);
  fireEvent.click(screen.getByRole('button', { name: 'Draft my card' }));
  expect((await screen.findByRole('alert')).textContent).toContain('empty card');

  fireEvent.click(screen.getByRole('button', { name: 'Draft my card' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Discard' }));
  expect(screen.getByRole('button', { name: 'Draft my card' })).toBeDefined();
  expect(screen.queryByText('Dash vs Echo')).toBeNull();
});
