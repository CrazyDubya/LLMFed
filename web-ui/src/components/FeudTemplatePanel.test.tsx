// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type FeudPlan } from '../api/client';
import FeudTemplatePanel from './FeudTemplatePanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const roster = [{ id: 'a', name: 'Ace' }, { id: 'b', name: 'Brute' }];
const plan: FeudPlan = {
  kind: 'revenge', label: 'Revenge', name: 'Unfinished Business',
  protagonist: { wrestler_id: 'a', name: 'Ace' }, antagonist: { wrestler_id: 'b', name: 'Brute' },
  destination: { name: 'Spring Slam', date: '2026-03-08' },
  beats: [
    { step: 1, segment: 'angle', title: 'Brute jumps Ace from behind', lead: 'b', date: '2026-02-01', show_id: 's', show: 'Weekly 0' },
    { step: 2, segment: 'promo', title: 'Ace vows to make Brute pay', lead: 'a', date: null, show_id: null, show: null },
  ],
};

it('previews the plan, then starts the feud', async () => {
  const preview = vi.spyOn(api, 'previewFeudTemplate').mockResolvedValue(plan);
  const start = vi.spyOn(api, 'startFeudTemplate').mockResolvedValue({ ...plan, storyline_id: 'sl' });
  const onStarted = vi.fn();
  render(<FeudTemplatePanel federationId="f" roster={roster} onStarted={onStarted} />);
  fireEvent.change(screen.getByLabelText('Protagonist'), { target: { value: 'a' } });
  fireEvent.change(screen.getByLabelText('Antagonist'), { target: { value: 'b' } });
  fireEvent.click(screen.getByRole('button', { name: 'Show the plan' }));
  const beats = await screen.findAllByTestId('feud-plan-beat');
  expect(beats.map(b => b.textContent)).toEqual([
    '1. Angle Brute jumps Ace from behindWeekly 0, 2026-02-01', '2. Promo Ace vows to make Brute payneeds a show',
  ]);
  expect(preview).toHaveBeenCalledWith('f', 'revenge', 'a', 'b');
  fireEvent.click(screen.getByRole('button', { name: 'Start this feud' }));
  expect(await screen.findByText('Started "Unfinished Business". Its plan is on the feud\'s page; nothing is booked yet.')).toBeDefined();
  expect(start).toHaveBeenCalledWith('f', 'revenge', 'a', 'b');
  expect(onStarted).toHaveBeenCalled();
});

it('asks for both wrestlers before previewing', () => {
  render(<FeudTemplatePanel federationId="f" roster={roster} onStarted={() => undefined} />);
  fireEvent.click(screen.getByRole('button', { name: 'Show the plan' }));
  expect(screen.getByText('Pick both wrestlers.')).toBeDefined();
});
