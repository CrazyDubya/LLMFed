// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type RivalsView } from '../api/client';
import RivalsPanel from './RivalsPanel';
import { invasionLine } from '../utils/rivals';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const base: RivalsView = {
  game_date: '2026-04-01',
  approaches: ['respect', 'trash_talk', 'truce', 'apologize', 'challenge'],
  responses: ['brawl', 'security', 'ignore'],
  max_invaders: 3,
  rivals: [{
    federation_id: 'f2', federation_name: 'Coastal Wrestling', short_name: 'CWI',
    promoter: { name: 'Margo Pike', style: 'old_school', style_label: 'Old school',
      catchphrase: 'Protect the business, kid.', respects: 'respect for the business',
      despises: 'disrespect in public' },
    regard: -12, mood: 'Cold', grudges: [{ date: '2026-03-20', reason: 'talked trash about us', weight: 14 }],
    truce_until: null, next_talk_date: null,
    shows: [{ id: 's9', name: 'Saturday Slam', game_date: '2026-04-05' }],
  }],
  talks: [],
  invasions: [],
  roster: [{ id: 'w1', name: 'Ace', popularity: 70 }, { id: 'w2', name: 'Blaze', popularity: 60 }],
};

it('talks to a rival with the approach and words you pick', async () => {
  vi.spyOn(api, 'getRivals').mockResolvedValue(base);
  const talked: RivalsView = {
    ...base,
    rivals: [{ ...base.rivals[0], next_talk_date: '2026-04-08' }],
    talks: [{ id: 't1', rival_federation_id: 'f2', game_date: '2026-04-01', approach: 'truce', words: 'Peace?',
      outcome: 'refused', outcome_label: 'Refused', regard_change: -2, reply: 'Not a chance. Not yet.',
      voiced_by_ai: false }],
  };
  const talk = vi.spyOn(api, 'talkToRival').mockResolvedValue(talked);
  renderWithQuery(<RivalsPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: /Margo Pike/ }));
  expect(screen.getByText('talked trash about us (2026-03-20)')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Approach'), { target: { value: 'truce' } });
  fireEvent.change(screen.getByLabelText('Your words (optional)'), { target: { value: 'Peace?' } });
  fireEvent.click(screen.getByRole('button', { name: 'Talk to Margo Pike' }));
  await waitFor(() => expect(talk).toHaveBeenCalledWith('w', 'f2', 'truce', 'Peace?'));
  expect(await screen.findByText('Not a chance. Not yet.')).toBeTruthy();
  expect(screen.getByText('Margo Pike takes your next call on 2026-04-08.')).toBeTruthy();
});

it('plans an invasion of a rival show with the wrestlers you tick', async () => {
  vi.spyOn(api, 'getRivals').mockResolvedValue(base);
  const planned: RivalsView = {
    ...base,
    invasions: [{ id: 'i1', direction: 'out', invader: { id: 'f1', name: 'NWF' }, target: { id: 'f2', name: 'CWI' },
      show: { id: 's9', name: 'Saturday Slam', game_date: '2026-04-05' }, wrestlers: [{ id: 'w1', name: 'Ace' }],
      reason: 'planned', response: null, status: 'planned', succeeded: null, effects: null,
      planned_date: '2026-04-01' }],
  };
  const plan = vi.spyOn(api, 'planInvasion').mockResolvedValue(planned);
  renderWithQuery(<RivalsPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: /Margo Pike/ }));
  const go = screen.getByRole('button', { name: 'Plan the invasion' }) as HTMLButtonElement;
  expect(go.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Crash one of their shows'), { target: { value: 's9' } });
  fireEvent.click(screen.getByLabelText('Ace'));
  fireEvent.click(go);
  await waitFor(() => expect(plan).toHaveBeenCalledWith('w', 's9', ['w1']));
  expect(await screen.findByText("Your Ace will crash CWI's Saturday Slam on 2026-04-05")).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Call it off' })).toBeTruthy();
});

it('answers an invasion coming your way', async () => {
  const incoming: RivalsView = {
    ...base,
    invasions: [{ id: 'i2', direction: 'in', invader: { id: 'f2', name: 'CWI' }, target: { id: 'f1', name: 'NWF' },
      show: { id: 's1', name: 'Friday Fury', game_date: '2026-04-04' }, wrestlers: [{ id: 'x1', name: 'Rook' }],
      reason: 'grudge', response: null, status: 'planned', succeeded: null, effects: null,
      planned_date: '2026-04-01' }],
  };
  vi.spyOn(api, 'getRivals').mockResolvedValue(incoming);
  const answered = { ...incoming, invasions: [{ ...incoming.invasions[0], response: 'security' }] };
  const answer = vi.spyOn(api, 'answerInvasion').mockResolvedValue(answered);
  renderWithQuery(<RivalsPanel worldId="w" />);
  expect(await screen.findByText("CWI's Rook will crash your Friday Fury on 2026-04-04")).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Call security' }));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('w', 'i2', 'security'));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Call security' }).getAttribute('aria-pressed'))
    .toBe('true'));
});

it('describes a finished invasion from your side', () => {
  const done = {
    id: 'i3', direction: 'in' as const, invader: { id: 'f2', name: 'CWI' }, target: { id: 'f1', name: 'NWF' },
    show: { id: 's1', name: 'Friday Fury', game_date: '2026-04-04' }, wrestlers: [{ id: 'x1', name: 'Rook' }],
    reason: 'grudge' as const, response: 'brawl', status: 'done' as const, succeeded: false, effects: null,
    planned_date: '2026-04-01',
  };
  expect(invasionLine(done)).toBe("CWI's Rook crashed your Friday Fury: it went your way");
});

it('says how a rival AI books its cards', async () => {
  vi.spyOn(api, 'getRivals').mockResolvedValue({
    ...base,
    rivals: [{ ...base.rivals[0], booker_style: { key: 'chaos', label: 'Chaos',
      description: 'Gimmick matches, stipulations and messy finishes all over the card.' } }],
  });
  renderWithQuery(<RivalsPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: /Margo Pike/ }));
  expect(screen.getByTestId('rival-booker-style').textContent)
    .toBe('Books like: Chaos. Gimmick matches, stipulations and messy finishes all over the card.');
});

it('answers a rival who rings first', async () => {
  const call = { id: 'c1', rival_federation_id: 'f2', kind: 'dare' as const, line: 'Scared?', status: 'ringing' as const,
    game_date: '2026-04-01', answer_by: '2026-04-07', outcome: null, regard_change: 0,
    choices: [{ key: 'take', label: 'Take the bet ($10,000)' }, { key: 'pass', label: 'Turn it down' }] };
  vi.spyOn(api, 'getRivals').mockResolvedValue({ ...base, calls: [call] });
  const answer = vi.spyOn(api, 'answerRivalCall').mockResolvedValue({
    ...base, calls: [{ ...call, status: 'running', outcome: "It's on.", choices: [] }] });
  renderWithQuery(<RivalsPanel worldId="w" />);
  expect((await screen.findByTestId('rival-call')).textContent).toContain('Margo Pike is on the phone: “Scared?”');
  fireEvent.click(screen.getByRole('button', { name: 'Take the bet ($10,000)' }));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('w', 'c1', 'take'));
  expect(await screen.findByText("It's on.")).toBeTruthy();
  expect(screen.queryByTestId('rival-call')).toBeNull();
});
