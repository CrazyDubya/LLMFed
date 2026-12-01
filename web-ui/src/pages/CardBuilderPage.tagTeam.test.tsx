// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function renderCardBuilder() {
  const roster = ['Avery', 'Blake', 'Casey', 'Drew', 'Ellis'].map((name, index) => ({ id: String(index), name }));
  const bookMatch = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': roster,
      '/game/federations/fed/championships': [],
    };
    if (path === '/game/shows/show/matches') bookMatch(JSON.parse(options.body as string));
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);
  return { roster, bookMatch };
}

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
