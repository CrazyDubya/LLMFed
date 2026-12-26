// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CupView } from '../api/client';
import CupPanel from './CupPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const none: CupView = { year: 2026, stage: null, host: null, brackets: [], nights: [], entries: null, past: [] };
const show = () => render(<MemoryRouter><CupPanel federationId="f" /></MemoryRouter>);

it('lets you change who you send without picking anyone twice', async () => {
  const roster = ['ace', 'bo', 'cy'].map(id => ({ wrestler_id: id, name: id.toUpperCase() }));
  vi.spyOn(api, 'getCup').mockResolvedValue({ ...none, stage: 'entries', host: 'NXT', entries: [
    { gender: 'male', key: 'men', chosen: ['ace', 'bo'], roster }, { gender: 'female', key: 'women', chosen: [], roster: [] }] });
  const enter = vi.spyOn(api, 'enterCup').mockResolvedValue(none);
  show();
  const second = await screen.findByLabelText('men entrant 2');
  expect(Array.from(second.querySelectorAll('option')).map(o => o.textContent)).toEqual(['BO', 'CY']);
  expect(screen.getByText('Nobody healthy to send.')).toBeDefined();
  fireEvent.change(second, { target: { value: 'cy' } });
  await waitFor(() => expect(enter).toHaveBeenCalledWith('f', 'male', ['ace', 'cy']));
});

it('shows the bracket, the nights and past winners', async () => {
  const a = { name: 'Ace', federation: 'RAW' }, b = { name: 'Bo', federation: 'NXT' };
  vi.spyOn(api, 'getCup').mockResolvedValue({ ...none, stage: 'running', host: 'RAW',
    nights: [{ show_id: 's', name: 'Night 1', date: '2026-09-05', done: true }],
    brackets: [{ key: 'men', name: 'The Cup 2026: Men', winner: null, rounds: [
      { round: 1, bouts: [{ a, b, winner: 'Ace' }, { a: b, b: null, winner: 'Bo' }] }, { round: 2, bouts: [{ a, b: null, winner: null }] }] }],
    past: [{ year: 2025, host: 'NXT', winners: { men: b } }] });
  show();
  expect((await screen.findByRole('link', { name: 'Night 1' })).getAttribute('href')).toBe('/show/s/page');
  expect(screen.getAllByRole('listitem').map(li => li.textContent)).toEqual([
    'Ace (RAW) vs Bo (NXT) · Ace', 'Bo (NXT) goes straight through', 'Ace (RAW) vs To be decided', '2025, hosted by NXT: Bo (NXT)']);
});
