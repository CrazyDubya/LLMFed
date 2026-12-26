// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type SchoolProspect, type SchoolView } from '../api/client';
import SchoolPanel from './SchoolPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const base: SchoolView = {
  budget: 300000,
  levels: [
    { level: 1, cost: 25000, weekly: 1500, gain: 1, slots: 3, label: 'Garage school' },
    { level: 2, cost: 50000, weekly: 3000, gain: 2, slots: 5, label: 'Training centre' },
  ],
  regions: [{ key: 'japan', label: 'Japan excursion', leans: ['technical'] },
    { key: 'mexico', label: 'Lucha in Mexico', leans: ['aerial'] }],
  scouting: [{ key: 'quick', cost: 2000, prospects: 2, spread: 15, label: 'Quick look' },
    { key: 'full', cost: 8000, prospects: 3, spread: 5, label: 'Full report' }],
  ready_rule: { weeks: 8, ring: 45, psychology: 35 },
  school: null, scouted: [], enrolled: [], alumni: [], coaches: [],
};

const kid: SchoolProspect = {
  id: 't1', wrestler_id: 'w1', name: 'Kenji Sato', age: 19, status: 'scouted', region: 'Japan excursion',
  report: [70, 80], ring: 30, psychology: 25, leans: ['technical'], weeks: 0, hurt_weeks: 0, ready: false,
  last_report: null, scouted_date: '2026-01-02', expires: '2026-02-01',
};

it('offers to open a school when there is none', async () => {
  vi.spyOn(api, 'getSchool').mockResolvedValue(base);
  const open = vi.spyOn(api, 'openSchool').mockResolvedValue({
    ...base, school: { level: 1, label: 'Garage school', slots: 3, weekly: 1500, opened: '2026-01-01', graduates: 0,
      coach: null, next_trip: '2026-01-01' } });
  renderWithQuery(<SchoolPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: /Open a school/ }));
  await waitFor(() => expect(open).toHaveBeenCalledWith('w'));
  expect(await screen.findByText(/Garage school: 0 of 3 places/)).toBeTruthy();
});

it('scouts the picked scene, enrolls, and only calls up who is ready', async () => {
  const school = { level: 1, label: 'Garage school', slots: 3, weekly: 1500, opened: '2026-01-01', graduates: 0,
    coach: null, next_trip: '2026-01-01' };
  vi.spyOn(api, 'getSchool').mockResolvedValue({ ...base, school });
  const scout = vi.spyOn(api, 'scoutProspects').mockResolvedValue({ ...base, school, scouted: [kid] });
  const enroll = vi.spyOn(api, 'enrollTrainee').mockResolvedValue({
    ...base, school, enrolled: [{ ...kid, status: 'enrolled', expires: null }] });
  renderWithQuery(<SchoolPanel worldId="w" />);
  fireEvent.change(await screen.findByLabelText('Scout'), { target: { value: 'mexico' } });
  fireEvent.click(screen.getByRole('button', { name: /Full report/ }));
  await waitFor(() => expect(scout).toHaveBeenCalledWith('w', 'mexico', 'full'));
  expect(await screen.findByText(/ceiling 70 to 80/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Enroll' }));
  await waitFor(() => expect(enroll).toHaveBeenCalledWith('w', 't1'));
  const callUp = await screen.findByRole('button', { name: 'Call up' });
  expect((callUp as HTMLButtonElement).disabled).toBe(true);
});
