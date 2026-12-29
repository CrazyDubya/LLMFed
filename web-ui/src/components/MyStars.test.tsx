// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import MyStars from './MyStars';
import MyStarsPanel from './MyStarsPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('rates a match, compares it with the game and takes it back', async () => {
  const none = { match_id: 'm', yours: null, game: 3.25, average: null, raters: 0 };
  vi.spyOn(api, 'getMyStars').mockResolvedValue(none);
  const rate = vi.spyOn(api, 'rateMatch').mockResolvedValueOnce({ ...none, yours: 4.5, average: 4, raters: 2 }).mockResolvedValue(none);
  render(<MyStars matchId="m" />);
  const pick = await screen.findByLabelText('Your stars');
  fireEvent.change(pick, { target: { value: '4.5' } });
  expect(await screen.findByText('1.25 more than the game gave it.')).toBeDefined();
  expect(screen.getByText('2 of you average 4.')).toBeDefined();
  fireEvent.change(pick, { target: { value: '' } });
  await waitFor(() => expect(rate).toHaveBeenLastCalledWith('m', null));
});

it('uses the stars it is given, hands new ones back, and hides when you can\'t rate', async () => {
  const ask = vi.spyOn(api, 'getMyStars');
  const given = { match_id: 'm', yours: 2, game: 3.25, average: null, raters: 1 };
  vi.spyOn(api, 'rateMatch').mockResolvedValue({ ...given, yours: 4 });
  const onRated = vi.fn();
  const { container, rerender } = render(<MyStars matchId="m" given={given} onRated={onRated} />);
  const pick = screen.getByLabelText<HTMLSelectElement>('Your stars');
  expect(pick.value).toBe('2');
  fireEvent.change(pick, { target: { value: '4' } });
  await waitFor(() => expect(onRated).toHaveBeenCalledWith({ ...given, yours: 4 }));
  expect(pick.value).toBe('4');
  rerender(<MyStars matchId="m" given={null} />);
  expect(container.textContent).toBe('');
  expect(ask).not.toHaveBeenCalled();
});

it('lists your favorites and your arguments with the game', async () => {
  const row = { match_id: 'm', show_id: 's', show: 'Big Night', date: '2026-03-14', names: ['Ana', 'Bo'], yours: 5, game: 3, apart: 2 };
  vi.spyOn(api, 'getMyStarList').mockResolvedValue({ count: 1, lean: 2, favorites: [row], arguments: [row] });
  render(<MemoryRouter><MyStarsPanel worldId="w" /></MemoryRouter>);
  expect(await screen.findByText(/You give 2 more stars/)).toBeDefined();
  expect(screen.getAllByText(/you 5, game 3.00/)).toHaveLength(2);
});
