// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Follows } from '../api/client';
import FollowButton from './FollowButton';
import FollowingPanel from './FollowingPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const view: Follows = {
  world_id: 'w', limit: 25,
  following: [
    { wrestler_id: 'a', name: 'Ace Storm', popularity: 70, promotion: 'Night Fight', titles: ['World Title'],
      injured: true, active: true, contract_ends: '2026-12-31',
      last_match: { date: '2026-02-01', show: 'Show 1', show_id: 's', result: 'lost', rating: 3.75 } },
    { wrestler_id: 'b', name: 'Bea Bolt', popularity: 50, promotion: null, titles: [], injured: false, active: true,
      contract_ends: null, last_match: null },
  ],
};

it('lists followed wrestlers with where they stand and their last match', async () => {
  vi.spyOn(api, 'getFollows').mockResolvedValue(view);
  render(<MemoryRouter><FollowingPanel worldId="w" /></MemoryRouter>);
  const rows = await screen.findAllByTestId('followed-wrestler');
  expect(rows[0].textContent).toBe(
    'Ace StormNight Fight · World Title · injured · contract to 2026-12-31Last: lost at Show 1, 2026-02-01 (3.75★)');
  expect(rows[1].textContent).toBe('Bea Boltfree agent');
  expect(screen.getByText('(2 of 25)')).toBeDefined();
});

it('explains how to follow when the list is empty', async () => {
  vi.spyOn(api, 'getFollows').mockResolvedValue({ ...view, following: [] });
  render(<MemoryRouter><FollowingPanel worldId="w" /></MemoryRouter>);
  expect(await screen.findByText(/Follow anyone from their wrestler page/)).toBeDefined();
});

it('follows and unfollows from the button', async () => {
  vi.spyOn(api, 'getFollowState').mockResolvedValue({ wrestler_id: 'a', following: false });
  const set = vi.spyOn(api, 'setFollow')
    .mockResolvedValueOnce({ wrestler_id: 'a', following: true })
    .mockResolvedValueOnce({ wrestler_id: 'a', following: false });
  render(<FollowButton wrestlerId="a" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Follow' }));
  expect(await screen.findByRole('button', { name: 'Following' })).toBeDefined();
  expect(set).toHaveBeenLastCalledWith('a', true);
  fireEvent.click(screen.getByRole('button', { name: 'Following' }));
  expect(await screen.findByRole('button', { name: 'Follow' })).toBeDefined();
  expect(set).toHaveBeenLastCalledWith('a', false);
});

it('shows why a follow was refused', async () => {
  vi.spyOn(api, 'getFollowState').mockResolvedValue({ wrestler_id: 'a', following: false });
  vi.spyOn(api, 'setFollow').mockRejectedValue(new Error('You can follow up to 25 wrestlers in a world. Unfollow one first.'));
  render(<FollowButton wrestlerId="a" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Follow' }));
  expect(await screen.findByText(/up to 25 wrestlers/)).toBeDefined();
});

it('follows a promotion or a title from the list', async () => {
  const options = [{ kind: 'promotion' as const, id: 'f', name: 'Night Fight' }, { kind: 'title' as const, id: 't', name: 'World Title' }];
  vi.spyOn(api, 'getFollows').mockResolvedValue({ ...view, following: [], subjects: { limit: 10, following: [], options } });
  const set = vi.spyOn(api, 'setSubjectFollow')
    .mockResolvedValueOnce({ limit: 10, options: [options[0]], following: [{ ...options[1], about: 'held by Ace Storm' }] })
    .mockResolvedValueOnce({ limit: 10, options, following: [] });
  render(<MemoryRouter><FollowingPanel worldId="w" /></MemoryRouter>);
  fireEvent.change(await screen.findByLabelText('Follow a promotion or a title'), { target: { value: 'title:t' } });
  fireEvent.click(screen.getByRole('button', { name: 'Follow' }));
  expect((await screen.findByTestId('followed-subject')).textContent).toContain('World Title held by Ace Storm');
  expect(set).toHaveBeenLastCalledWith('w', options[1], true);
  fireEvent.click(screen.getByRole('button', { name: 'Unfollow World Title' }));
  await vi.waitFor(() => expect(screen.queryByTestId('followed-subject')).toBeNull());
});
