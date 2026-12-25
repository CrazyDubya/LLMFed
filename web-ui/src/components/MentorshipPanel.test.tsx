// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import MentorshipPanel from './MentorshipPanel';

const open = {
  federation_id: 'f', cap: 80, pairs: [],
  mentors: [{ id: 'v', name: 'Vet', teaches: [
    { skill: 'aerial', name: 'flying', level: 90, cap: 80 }, { skill: 'psychology', name: 'ring psychology', level: 75, cap: 70 }] }],
  rookies: [{ id: 'k', name: 'Kid', levels: { aerial: 40, psychology: 40 } }],
};
const paired = {
  ...open, mentors: [], rookies: [],
  pairs: [{ id: 'm1', started: '2026-04-01', mentor_id: 'v', mentor: 'Vet', protege_id: 'k', protege: 'Kid',
    skill: 'aerial', skill_name: 'flying', level: 41, cap: 80 }],
};

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('starts a mentorship and lists it', async () => {
  vi.spyOn(api, 'getMentorships').mockResolvedValue(open);
  const start = vi.spyOn(api, 'startMentorship').mockResolvedValue(paired);
  render(<MentorshipPanel federationId="f" />);
  fireEvent.change(await screen.findByLabelText('Veteran'), { target: { value: 'v' } });
  fireEvent.change(screen.getByLabelText('Rookie'), { target: { value: 'k' } });
  expect(screen.getByText('They would work on flying, from 40 up to 80.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Start mentorship' }));
  await vi.waitFor(() => expect(start).toHaveBeenCalledWith('f', 'v', 'k'));
  expect((await screen.findByTestId('mentorship-row')).textContent).toContain('Vet teaching Kid · flying 41 of 80');
});

it('ends a mentorship', async () => {
  vi.spyOn(api, 'getMentorships').mockResolvedValue(paired);
  const end = vi.spyOn(api, 'endMentorship').mockResolvedValue({ ...paired, pairs: [], mentors: open.mentors, rookies: open.rookies });
  render(<MentorshipPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'End' }));
  await vi.waitFor(() => expect(end).toHaveBeenCalledWith('f', 'm1'));
  expect(await screen.findByRole('button', { name: 'Start mentorship' })).toBeTruthy();
});

it('stays hidden with nobody to pair', async () => {
  const load = vi.spyOn(api, 'getMentorships').mockResolvedValue({ ...open, rookies: [] });
  const { container } = render(<MentorshipPanel federationId="f" />);
  await vi.waitFor(() => expect(load).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
