// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type TouringTitle } from '../api/client';
import TouringTitlePanel from './TouringTitlePanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const none: TouringTitle = { tour: null, promotions: [{ id: 'east', name: 'East', played: false }, { id: 'riv', name: 'Riv', played: true }] };
const on: TouringTitle = {
  promotions: [],
  tour: {
    name: 'Open Road', title_id: 't', champion: 'Ada', since: '2026-03-09', defenses: 1, home: 'East', members: ['East', 'War'], member: true, invited: false,
    next: '2026-03-30', stop: null, past: [{ on: '2026-03-09', show: 'East Live', host: 'East', match: 'Bo against Ada', rating: 4, champion: 'Ada', changed: true }],
    roster: [{ id: 'w1', name: 'Cy' }], challenger: null, can_choose: true,
  },
};

it('starts a tour and says who refused', async () => {
  vi.spyOn(api, 'getTouringTitle').mockResolvedValue(none);
  const start = vi.spyOn(api, 'startTouringTitle').mockResolvedValue({ ...on, said: { joined: ['East'], refused: ['Riv'], invited: [] } });
  render(<TouringTitlePanel federationId="war" />);
  const go = await screen.findByRole('button', { name: 'Start the tour' }) as HTMLButtonElement;
  fireEvent.change(screen.getByLabelText('Title name'), { target: { value: 'Open Road' } });
  expect(go.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText('East'));
  fireEvent.change(screen.getByLabelText("Who it's for"), { target: { value: 'women' } });
  fireEvent.click(go);
  expect(await screen.findByText('Riv said no.')).toBeTruthy();
  expect(start).toHaveBeenCalledWith('war', 'Open Road', 'women', ['east']);
  expect(screen.getByText(/of East holds it, 1 defense in/)).toBeTruthy();
});

it('picks a challenger and shows a refusal', async () => {
  vi.spyOn(api, 'getTouringTitle').mockResolvedValue(on);
  const choose = vi.spyOn(api, 'chooseChallenger').mockRejectedValue(new Error('That match is on your card already.'));
  render(<TouringTitlePanel federationId="war" />);
  fireEvent.change(await screen.findByLabelText(/they meet/), { target: { value: 'w1' } });
  expect((await screen.findByRole('alert')).textContent).toBe('That match is on your card already.');
  expect(choose).toHaveBeenCalledWith('war', 'w1');
  expect(screen.getByText(/East Live: Bo against Ada. New champion: Ada/)).toBeTruthy();
});

it('lets someone outside join', async () => {
  const tour = { ...on.tour!, member: false, invited: true, champion: null, roster: undefined };
  vi.spyOn(api, 'getTouringTitle').mockResolvedValue({ ...on, tour });
  const join = vi.spyOn(api, 'joinTouringTitle').mockResolvedValue(on);
  render(<TouringTitlePanel federationId="riv" />);
  expect(await screen.findByText(/The title is vacant/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Join the tour' }));
  expect(await screen.findByRole('button', { name: 'Leave the tour' })).toBeTruthy();
  expect(join).toHaveBeenCalledWith('riv');
});
