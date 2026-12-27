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
  const roster = ['Avery', 'Blake', 'Casey', 'Drew', 'Ellis', 'Frankie', 'Gale', 'Harper'].map((name, index) => ({ id: String(index), name }));
  const bookMatch = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show', federation_id: 'fed' }, segments: [] },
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
  return { bookMatch };
}

it('offers only the I Quit finish for an I Quit match and sends it', async () => {
  const { bookMatch } = renderCardBuilder();
  const type = await screen.findByLabelText('Match Type');
  fireEvent.change(type, { target: { value: 'i_quit' } });
  const finish = screen.getByLabelText<HTMLSelectElement>('Planned Finish');
  expect(Array.from(finish.options).map(o => o.textContent)).toEqual(['I Quit']);
  expect(screen.getByText(/someone says "I quit"/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: /Avery/ }));
  fireEvent.click(screen.getByRole('button', { name: /Blake/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Book Match (2 wrestlers)' }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({ match_type: 'i_quit', planned_finish: 'i_quit' }));
});

it('takes three or four wrestlers for a handicap match', async () => {
  const { bookMatch } = renderCardBuilder();
  fireEvent.change(await screen.findByLabelText('Match Type'), { target: { value: 'handicap' } });
  expect(screen.getByText(/Select 3 or 4 wrestlers/)).toBeTruthy();
  for (const name of ['Avery', 'Blake', 'Casey', 'Drew', 'Ellis']) {
    fireEvent.click(screen.getByRole('button', { name: new RegExp(name) }));
  }
  fireEvent.click(screen.getByRole('button', { name: 'Book Match (4 wrestlers)' }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    match_type: 'handicap', participant_ids: ['0', '1', '2', '3'],
  }));
});

it('books a mixed tag gimmick match with four wrestlers in two teams', async () => {
  const { bookMatch } = renderCardBuilder();
  fireEvent.change(await screen.findByLabelText('Match Type'), { target: { value: 'mixed_tag' } });
  expect(screen.getByText(/each team is a man and a woman/)).toBeTruthy();
  for (const name of ['Avery', 'Blake', 'Casey', 'Drew']) {
    fireEvent.click(screen.getByRole('button', { name: new RegExp(name) }));
  }
  expect(screen.getByText(/Avery & Blake vs\.? Casey & Drew/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Book Match (4 wrestlers)' }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    match_type: 'mixed_tag', participant_ids: ['0', '1', '2', '3'],
  }));
});

it('books War Games only with two even teams', async () => {
  const { bookMatch } = renderCardBuilder();
  fireEvent.change(await screen.findByLabelText('Match Type'), { target: { value: 'war_games' } });
  expect(screen.getByText(/Nobody can win until everyone is in/)).toBeTruthy();
  const names = ['Avery', 'Blake', 'Casey', 'Drew', 'Ellis', 'Frankie', 'Gale', 'Harper'];
  for (const name of names.slice(0, 7)) {
    fireEvent.click(screen.getByRole('button', { name: new RegExp(name) }));
  }
  const sevenButton = screen.getByRole('button', { name: /Book Match/ }) as HTMLButtonElement;
  expect(sevenButton.disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: /Harper/ }));
  expect(screen.getByText(/Avery & Blake & Casey & Drew vs\.? Ellis & Frankie & Gale & Harper/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Book Match (8 wrestlers)' }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    match_type: 'war_games', participant_ids: ['0', '1', '2', '3', '4', '5', '6', '7'],
  }));
});

it('puts stakes on a one-on-one match and hides them otherwise', async () => {
  const { bookMatch } = renderCardBuilder();
  await screen.findByLabelText('Match Type');
  expect(screen.queryByLabelText('Stakes (optional)')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /Avery/ }));
  fireEvent.click(screen.getByRole('button', { name: /Blake/ }));
  const stakes = screen.getByLabelText<HTMLSelectElement>('Stakes (optional)');
  expect(Array.from(stakes.options).map(o => o.value)).toEqual(['', 'loser_leaves_town', 'career', 'hair', 'stable_disbands']);
  fireEvent.change(stakes, { target: { value: 'career' } });
  fireEvent.click(screen.getByRole('button', { name: 'Book Match (2 wrestlers)' }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({ stakes: 'career' }));
});

it('offers no stakes for a triple threat', async () => {
  renderCardBuilder();
  fireEvent.change(await screen.findByLabelText('Match Type'), { target: { value: 'triple_threat' } });
  fireEvent.click(screen.getByRole('button', { name: /Avery/ }));
  fireEvent.click(screen.getByRole('button', { name: /Blake/ }));
  expect(screen.queryByLabelText('Stakes (optional)')).toBeNull();
});
