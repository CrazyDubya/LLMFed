// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function renderCardBuilder(segments: unknown[] = []) {
  const roster = ['Avery', 'Blake', 'Casey', 'Drew', 'Ellis'].map((name, index) => ({ id: String(index), name }));
  const bookMatch = vi.fn();
  const savePreset = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show', federation_id: 'fed' }, segments },
      '/game/federations/fed/roster': roster,
      '/game/federations/fed/championships': [],
    };
    if (path === '/game/shows/show/matches') bookMatch(JSON.parse(options.body as string));
    if (path === '/game/shows/show/preset' && options.method === 'POST') savePreset();
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);
  return { roster, bookMatch, savePreset };
}

it('can save the card layout and fill an empty match slot without changing its format', async () => {
  const { bookMatch, savePreset } = renderCardBuilder([{
    id: 'match-slot', position: 1, slot: { match_type: 'cage' }, segment_type: 'match',
    match_id: null, participants: [], planned_duration_minutes: 25,
  }]);
  fireEvent.click(await screen.findByRole('button', { name: 'Save as Preset' }));
  await screen.findByText(/Preset saved/);
  expect(savePreset).toHaveBeenCalledTimes(1);
  expect(screen.getByText('Empty match slot · Cage · 25 min')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Fill Slot' }));
  expect(screen.getByRole('heading', { name: 'Fill Match Slot #1' })).toBeTruthy();
  expect(screen.getByDisplayValue<HTMLSelectElement>('Cage').disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: /Avery/ }));
  fireEvent.click(screen.getByRole('button', { name: /Blake/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Book Match (2 wrestlers)' }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    match_type: 'cage', slot_id: 'match-slot', participant_ids: ['0', '1'],
  }));
  await screen.findByRole('heading', { name: 'Book a Match' });
});

it('lets a promoter fill a ladder slot with three wrestlers', async () => {
  const { roster, bookMatch } = renderCardBuilder([{
    id: 'ladder-slot', position: 1, slot: { match_type: 'ladder' }, segment_type: 'match',
    match_id: null, participants: [], planned_duration_minutes: 25,
  }]);
  fireEvent.click(await screen.findByRole('button', { name: 'Fill Slot' }));
  roster.slice(0, 3).forEach(({ name }) => fireEvent.click(screen.getByRole('button', { name: new RegExp(name) })));
  fireEvent.click(screen.getByRole('button', { name: 'Book Match (3 wrestlers)' }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    match_type: 'ladder', slot_id: 'ladder-slot', participant_ids: ['0', '1', '2'],
  }));
  await screen.findByRole('heading', { name: 'Book a Match' });
});

it('explains the tag team requirement and only lets four selected wrestlers be booked', async () => {
  const { roster, bookMatch } = renderCardBuilder();
  fireEvent.change(await screen.findByDisplayValue('Singles'), { target: { value: 'tag_team' } });

  const [first, second, third, fourth, fifth] = roster.map(({ name }) =>
    screen.getByRole<HTMLButtonElement>('button', { name: new RegExp(name) }),
  );
  fireEvent.click(third);
  fireEvent.click(first);
  expect(screen.getByText('Casey & Avery')).toBeTruthy();
  const submit = screen.getByRole<HTMLButtonElement>('button', { name: 'Book Match (2 wrestlers)' });
  expect(submit.disabled).toBe(true);
  expect(screen.getByRole('group', {
    name: /Participants/,
    description: 'Select exactly 4 wrestlers for a tag team match.',
  })).toBeTruthy();
  fireEvent.click(submit);
  expect(bookMatch).not.toHaveBeenCalled();

  fireEvent.click(second);
  expect(screen.getByText('Casey & Avery vs Blake')).toBeTruthy();
  expect(submit.disabled).toBe(true);
  fireEvent.click(fourth);
  expect(screen.getByText('Casey & Avery vs Blake & Drew')).toBeTruthy();
  expect(submit.disabled).toBe(false);
  expect(fifth.disabled).toBe(true);
  fireEvent.click(fifth);
  expect(submit.textContent).toBe('Book Match (4 wrestlers)');

  fireEvent.click(fourth);
  expect(submit.disabled).toBe(true);
  expect(fifth.disabled).toBe(false);
  fireEvent.click(fifth);
  expect(screen.getByText('Casey & Avery vs Blake & Ellis')).toBeTruthy();
  expect(submit.disabled).toBe(false);
  fireEvent.click(submit);
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    match_type: 'tag_team',
    participant_ids: ['2', '0', '1', '4'],
  }));
  await screen.findByRole('button', { name: 'Book Match (0 wrestlers)' });
});

it.each([
  { matchType: 'singles', count: 2, label: 'singles' },
  { matchType: 'triple_threat', count: 3, label: 'triple threat' },
  { matchType: 'fatal_four_way', count: 4, label: 'fatal four way' },
])('only lets $count wrestlers be booked for $label', async ({ matchType, count, label }) => {
  const { roster, bookMatch } = renderCardBuilder();
  const select = await screen.findByDisplayValue('Singles');
  if (matchType !== 'singles') fireEvent.change(select, { target: { value: matchType } });
  const buttons = roster.map(({ name }) =>
    screen.getByRole<HTMLButtonElement>('button', { name: new RegExp(name) }),
  );
  buttons.slice(0, count - 1).forEach(button => fireEvent.click(button));

  const submit = screen.getByRole<HTMLButtonElement>('button', { name: /Book Match/ });
  expect(submit.disabled).toBe(true);
  fireEvent.click(submit);
  expect(bookMatch).not.toHaveBeenCalled();
  expect(screen.getByRole('group', {
    name: /Participants/,
    description: `Select exactly ${count} wrestlers for a ${label} match.`,
  })).toBeTruthy();

  fireEvent.click(buttons[count - 1]);
  expect(screen.getByText(roster.slice(0, count).map(({ name }) => name).join(' vs '))).toBeTruthy();
  expect(submit.disabled).toBe(false);
  expect(buttons[count].disabled).toBe(true);
  expect(buttons[count - 1].disabled).toBe(false);
  fireEvent.click(submit);
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    match_type: matchType,
    participant_ids: roster.slice(0, count).map(({ id }) => id),
  }));
  await screen.findByRole('button', { name: 'Book Match (0 wrestlers)' });
});
