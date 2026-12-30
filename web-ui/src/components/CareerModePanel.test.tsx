// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CareerView } from '../api/client';
import CareerModePanel from './CareerModePanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const base: CareerView = {
  wrestler: {
    id: 'w9', name: 'Ace', alignment: 'face', popularity: 55, morale: 70, condition: 90,
    is_active: true, is_injured: false, injury_return_date: null, gimmick_changes: 0,
  },
  today: '2027-03-01',
  booker: 'ai',
  character: { name: 'Ace', archetype: 'underdog_face', description: null, staleness: 40, effectiveness: 50 },
  character_history: [],
  pending_pitch: null,
  can_pitch_from: null,
  agent: 'none',
  side_earnings: 0,
  can_gig_from: null,
  posted_today: false,
  hurt_until: null,
  farewell_shows_left: null,
  legacy: { score: 42, title_reigns: 1, years: 6, hall_of_famer: false, hall_of_fame_bar: 50 },
  moves: [{ id: 'm1', kind: 'gig', status: 'done', outcome: 'Autograph signing: $1,500.', move_date: '2027-02-20' }],
  options: {
    archetypes: ['underdog_face', 'silent_assassin'],
    alignments: ['face', 'heel', 'tweener'],
    agents: [{ key: 'none', title: 'No agent', detail: 'You negotiate yourself.' },
      { key: 'steady', title: 'Steady agent', detail: 'Takes 5%.' }],
    gigs: [{ key: 'signing', title: 'Autograph signing', detail: '$1,500' },
      { key: 'podcast', title: 'Podcast guest spot', detail: '$800' }],
    tones: [{ key: 'hype', title: 'Hype up your next match' }, { key: 'callout', title: 'Call someone out' }],
    callout_targets: [{ id: 'w2', name: 'Bolt' }],
    farewell_max: 10,
  },
};

it('stays hidden when the career cannot be read', async () => {
  vi.spyOn(api, 'getCareer').mockRejectedValue(new Error('nope'));
  const { container } = renderWithQuery(<CareerModePanel worldId="x" wrestlerId="w9" />);
  await waitFor(() => expect(api.getCareer).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('pitches a character and takes a gig', async () => {
  vi.spyOn(api, 'getCareer').mockResolvedValue(base);
  const pitch = vi.spyOn(api, 'pitchCharacter').mockResolvedValue({ ...base, can_pitch_from: '2027-03-31' });
  const gig = vi.spyOn(api, 'takeSideGig').mockResolvedValue({ ...base, side_earnings: 1500, can_gig_from: '2027-03-08' });
  renderWithQuery(<CareerModePanel worldId="x" wrestlerId="w9" />);
  expect(await screen.findByText('Your career moves')).toBeTruthy();
  expect(screen.getByText('Autograph signing: $1,500.')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Character name'), { target: { value: 'Night Shift' } });
  fireEvent.change(screen.getByLabelText('Character type'), { target: { value: 'silent_assassin' } });
  fireEvent.change(screen.getByLabelText('Your pitch'), { target: { value: 'Only after midnight.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Pitch it' }));
  await waitFor(() => expect(pitch).toHaveBeenCalledWith('x', 'w9', {
    gimmick_name: 'Night Shift', archetype: 'silent_assassin', alignment: 'face', pitch: 'Only after midnight.',
  }));
  expect(await screen.findByText('The booker will hear a new pitch from 2027-03-31.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Autograph signing' }));
  await waitFor(() => expect(gig).toHaveBeenCalledWith('x', 'w9', 'signing'));
  expect((await screen.findByRole('button', { name: 'Podcast guest spot' })).hasAttribute('disabled')).toBe(true);
});

it('works hurt, calls someone out and asks before retiring', async () => {
  const hurt = { ...base, wrestler: { ...base.wrestler, is_injured: true, injury_return_date: '2027-04-01' } };
  vi.spyOn(api, 'getCareer').mockResolvedValue(hurt);
  const work = vi.spyOn(api, 'workHurt').mockResolvedValue({ ...base, hurt_until: '2027-04-01' });
  const post = vi.spyOn(api, 'postSocial').mockResolvedValue({ ...base, posted_today: true, hurt_until: '2027-04-01' });
  const retire = vi.spyOn(api, 'announceFarewell').mockResolvedValue(base);
  renderWithQuery(<CareerModePanel worldId="x" wrestlerId="w9" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Work hurt' }));
  await waitFor(() => expect(work).toHaveBeenCalledWith('x', 'w9', true));
  expect(await screen.findByRole('button', { name: 'Sit out and heal' })).toBeTruthy();

  fireEvent.change(screen.getByLabelText('Post'), { target: { value: 'Come get it.' } });
  fireEvent.change(screen.getByLabelText('Tone'), { target: { value: 'callout' } });
  expect(screen.getByRole('button', { name: 'Post' }).hasAttribute('disabled')).toBe(true);
  fireEvent.change(screen.getByLabelText("Who you're calling out"), { target: { value: 'w2' } });
  fireEvent.click(screen.getByRole('button', { name: 'Post' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('x', 'w9', {
    text: 'Come get it.', tone: 'callout', target_wrestler_id: 'w2',
  }));

  fireEvent.click(screen.getByRole('button', { name: 'Retire now' }));
  expect(retire).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Yes, retire now' }));
  await waitFor(() => expect(retire).toHaveBeenCalledWith('x', 'w9', 0));
});
