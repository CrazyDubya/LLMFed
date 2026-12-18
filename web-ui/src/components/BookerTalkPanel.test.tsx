// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type BookerTalk, type BookerTalkView } from '../api/client';
import BookerTalkPanel from './BookerTalkPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const base: BookerTalkView = {
  asks: ['match', 'challenge', 'title_shot', 'feud', 'alliance'],
  roster: [
    { id: 'w2', name: 'Bolt', popularity: 60, can_face: true },
    { id: 'w3', name: 'Mara', popularity: 50, can_face: false },
  ],
  titles: [{ id: 't1', name: 'World Title' }],
  can_talk: true,
  blocked_by: null,
  max_chars: 600,
  talks: [],
};

it('asks for a match with someone in the division and shows the answer', async () => {
  vi.spyOn(api, 'getBookerTalks').mockResolvedValue(base);
  const answered: BookerTalk = {
    id: 'k1', talk_date: '2027-03-01', ask: 'challenge', ask_text: 'a match with Bolt', target_name: 'Bolt',
    title_name: null, words: 'I want him.', pitch_score: 3, status: 'granted', answered: true,
    reply: 'Alright, you sold me.', voiced_by_ai: false, booker: 'Iron League', booker_is_player: false,
  };
  const talk = vi.spyOn(api, 'talkToBooker').mockResolvedValue({
    ...base,
    can_talk: false,
    blocked_by: 'An earlier request of yours is still with the booker.',
    talk: answered,
    talks: [answered],
  });
  renderWithQuery(<BookerTalkPanel worldId="wd" wrestlerId="w9" />);
  fireEvent.change(await screen.findByLabelText('What do you want?'), { target: { value: 'challenge' } });
  const who = screen.getByLabelText('Who');
  expect(screen.queryByRole('option', { name: 'Mara' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Ask the booker' })).toHaveProperty('disabled', true);
  fireEvent.change(who, { target: { value: 'w2' } });
  fireEvent.change(screen.getByLabelText('Make your case'), { target: { value: 'I want him.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Ask the booker' }));
  await waitFor(() => expect(talk).toHaveBeenCalledWith('wd', 'w9', {
    ask: 'challenge', words: 'I want him.', target_wrestler_id: 'w2', championship_id: undefined,
  }));
  expect(await screen.findByText(/Alright, you sold me/)).toBeTruthy();
  expect(screen.getByText(/still with the booker/)).toBeTruthy();
});

it('shows why they cannot talk yet and a promoter who has not answered', async () => {
  vi.spyOn(api, 'getBookerTalks').mockResolvedValue({
    ...base,
    can_talk: false,
    blocked_by: 'You talked to the booker lately. Your next talk can be on 2027-03-08.',
    talks: [{
      id: 'k2', talk_date: '2027-03-01', ask: 'match', ask_text: 'a match on the next show', target_name: null,
      title_name: null, words: null, pitch_score: null, status: 'pending', answered: false, reply: null,
      voiced_by_ai: false, booker: 'Home Fed', booker_is_player: true,
    }],
  });
  renderWithQuery(<BookerTalkPanel worldId="wd" wrestlerId="w9" />);
  expect(await screen.findByText(/next talk can be on 2027-03-08/)).toBeTruthy();
  expect(screen.getByText('Your promoter will answer.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Ask the booker' })).toBeNull();
});
