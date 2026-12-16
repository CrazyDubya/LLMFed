// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type InjuryPlanResult } from '../api/client';
import InjuryStatus, { injuryLabel } from './InjuryStatus';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const roster = [{ id: 'ace', name: 'Ace' }, { id: 'brute', name: 'Brute' }];
const hurt = {
  id: 'ace', name: 'Ace', is_injured: true, injury_return_date: '2026-04-12',
  injury: { body_part: 'knee', severity: 'moderate' as const, plan: 'rest' as const },
};
const done = {} as InjuryPlanResult;

it('labels an injury by severity and body part', () => {
  expect(injuryLabel(hurt.injury)).toBe('moderate knee');
  expect(injuryLabel(null)).toBe('injured');
});

it('shows a healthy wrestler as active with nothing to decide', () => {
  render(<InjuryStatus federationId="f1" wrestler={{ id: 'brute', name: 'Brute', is_injured: false }}
                       roster={roster} onChanged={vi.fn()} />);
  expect(screen.getByText('Active')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});

it('rushes an injured wrestler back', async () => {
  const set = vi.spyOn(api, 'setInjuryPlan').mockResolvedValue(done);
  const changed = vi.fn();
  render(<InjuryStatus federationId="f1" wrestler={hurt} roster={roster} onChanged={changed} />);
  expect(screen.getByText('INJURED: moderate knee')).toBeTruthy();
  expect(screen.getByText('Back 2026-04-12')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Rush back' }));
  await waitFor(() => expect(changed).toHaveBeenCalled());
  expect(set).toHaveBeenCalledWith('f1', 'ace', 'rush', undefined);
});

it('writes an injured wrestler off TV with someone to blame', async () => {
  const set = vi.spyOn(api, 'setInjuryPlan').mockResolvedValue(done);
  render(<InjuryStatus federationId="f1" wrestler={hurt} roster={roster} onChanged={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: 'Write off TV' }));
  fireEvent.change(screen.getByLabelText('Who takes the blame'), { target: { value: 'brute' } });
  expect(screen.queryByRole('option', { name: 'Ace' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Write off' }));
  await waitFor(() => expect(set).toHaveBeenCalledWith('f1', 'ace', 'write_off', 'brute'));
});

it('rests someone who is working hurt, and reports a refusal', async () => {
  vi.spyOn(api, 'setInjuryPlan').mockRejectedValue(new Error("Ace isn't working hurt."));
  const onError = vi.fn();
  render(<InjuryStatus federationId="f1" onChanged={vi.fn()} onError={onError} roster={roster}
                       wrestler={{ ...hurt, is_injured: false, injury_return_date: null,
                         injury: { ...hurt.injury, plan: 'rush', heals_on: '2026-04-12' } }} />);
  expect(screen.getByText('Working hurt (moderate knee)')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Rest' }));
  await waitFor(() => expect(onError).toHaveBeenCalledWith("Ace isn't working hurt."));
});

it('shows a written-off wrestler without buttons', () => {
  render(<InjuryStatus federationId="f1" roster={roster} onChanged={vi.fn()}
                       wrestler={{ ...hurt, injury: { ...hurt.injury, plan: 'written_off' } }} />);
  expect(screen.getByText('Written off TV')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});

it('shows time off as a rest with nothing to decide', () => {
  render(<InjuryStatus federationId="f1" roster={roster} onChanged={vi.fn()}
                       wrestler={{ ...hurt, injury: { body_part: null, severity: null, plan: 'time_off' } }} />);
  expect(screen.getByText('On time off')).toBeTruthy();
  expect(screen.getByText('Back 2026-04-12')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});
