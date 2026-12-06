// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { FederationVision } from '../../api/client';
import CreativeTab from './CreativeTab';
import { storylinesForSave } from '../../utils/creativePlan';

afterEach(cleanup);

function wrestler(id: string, name: string, popularity: number, drift: 'hot' | 'cold' | null = null) {
  return { id, name, popularity, is_injured: false, direction: 'established', protected: false, weeks_at_tier: 2, drift };
}

function makePlan(overrides: Partial<FederationVision> = {}): FederationVision {
  return {
    federation_id: 'fed',
    identity: 'Hard-hitting workrate promotion',
    long_term_goal: 'Build a new top star',
    roster_size: 5,
    min_roster: 4,
    unplaced: [{ id: 'eve', name: 'Eve Rook' }],
    tiers: [
      { tier: 'main_event', label: 'Main event', expected_popularity: 70, wrestlers: [wrestler('atlas', 'Atlas Stone', 74)] },
      { tier: 'upper_midcard', label: 'Upper midcard', expected_popularity: 55, wrestlers: [wrestler('blake', 'Blake Mercer', 80, 'hot')] },
      { tier: 'midcard', label: 'Midcard', expected_popularity: 40, wrestlers: [wrestler('cruz', 'Cruz Vela', 42)] },
      { tier: 'lower_card', label: 'Lower card', expected_popularity: 25, wrestlers: [wrestler('dax', 'Dax Hale', 20)] },
      { tier: 'jobber', label: 'Enhancement', expected_popularity: 15, wrestlers: [] },
    ],
    drift_warnings: [{
      wrestler_id: 'blake', name: 'Blake Mercer', tier: 'upper_midcard', kind: 'hot', popularity: 80, expected: 55,
      message: 'Blake Mercer is booked at upper midcard, but their popularity (80) is 25 above what that tier expects (55).',
    }],
    trajectories: [],
    title_pipelines: [{
      championship_id: 'belt', name: 'World Championship', is_tag_team: false, holder_id: 'atlas',
      holder_name: 'Atlas Stone', planned_reign_weeks: 12, next_challengers: [{ id: 'blake', name: 'Blake Mercer' }],
    }],
    planned_storylines: [
      { index: 0, type: 'feud', status: 'penciled', notes: null, wrestlers: [{ id: 'atlas', name: 'Atlas Stone' }, { id: 'blake', name: 'Blake Mercer' }],
        target_ppv_id: 'summit', target_ppv_name: 'Summit Slam', target_ppv_date: '2026-04-01' },
      { index: 1, type: 'betrayal', status: 'cancelled', notes: 'Planned betrayal', wrestlers: [{ id: 'cruz', name: 'Cruz Vela' }, { id: 'gone', name: 'Gone Guy' }],
        target_ppv_id: null, target_ppv_name: null, target_ppv_date: null },
      { index: 2, type: 'alliance', status: 'ink', notes: null, wrestlers: [{ id: 'cruz', name: 'Cruz Vela' }, { id: 'dax', name: 'Dax Hale' }],
        target_ppv_id: 'past', target_ppv_name: null, target_ppv_date: null },
    ],
    upcoming_ppvs: [{ id: 'summit', name: 'Summit Slam', scheduled_date: '2026-04-01', is_crown_jewel: true }],
    adaptation_log: [{ date: '2026-03-02', change: 'Dax Hale moved from midcard to lower card', reason: 'promoter' }],
    ...overrides,
  };
}

function renderTab(plan = makePlan(), onSave = vi.fn(async () => true), onRegenerate = vi.fn(async () => true)) {
  render(<CreativeTab plan={plan} error="" saving={false} onSave={onSave} onRegenerate={onRegenerate} onRetry={() => {}} />);
  return { onSave, onRegenerate };
}

it('shows identity, drift, tiers, title lines, planned feuds by PPV and the change log', () => {
  renderTab();
  expect(screen.getByText('Hard-hitting workrate promotion')).toBeDefined();
  expect(screen.getByText('Long-term goal: Build a new top star')).toBeDefined();
  const drift = screen.getByRole('region', { name: 'Drift (1)' });
  expect(within(drift).getByText(/Blake Mercer is booked at upper midcard/)).toBeDefined();
  expect(screen.getByText('Hotter than this spot')).toBeDefined();
  const title = screen.getByRole('listitem', { name: 'World Championship' });
  expect(within(title).getByText(/held by Atlas Stone · planned reign 12 weeks/)).toBeDefined();
  expect(within(title).getByText('1. Blake Mercer')).toBeDefined();
  const feuds = screen.getByRole('region', { name: 'Planned feuds' });
  expect(within(feuds).getByText('Summit Slam (2026-04-01) · crown jewel')).toBeDefined();
  expect(within(feuds).getByText('Not aimed at a PPV yet')).toBeDefined();
  expect(screen.getByText('Dax Hale moved from midcard to lower card')).toBeDefined();
  expect(within(screen.getByRole('region', { name: 'Push tiers' })).getByText('Eve Rook')).toBeDefined();
});

it('moves a wrestler to another tier and places an unplaced one', () => {
  const { onSave } = renderTab();
  fireEvent.change(screen.getByRole('combobox', { name: 'Tier for Dax Hale' }), { target: { value: 'midcard' } });
  expect(onSave).toHaveBeenCalledWith({ tiers: { dax: 'midcard' } });
  fireEvent.change(screen.getByRole('combobox', { name: 'Tier for Eve Rook' }), { target: { value: 'jobber' } });
  expect(onSave).toHaveBeenCalledWith({ tiers: { eve: 'jobber' } });
});

it('edits the title line without offering the champion', async () => {
  const { onSave } = renderTab();
  const title = within(screen.getByRole('listitem', { name: 'World Championship' }));
  const add = title.getByRole('combobox', { name: 'Add challenger for World Championship' });
  const options = within(add).getAllByRole('option').map(o => o.textContent);
  expect(options).not.toContain('Atlas Stone');
  expect(options).not.toContain('Blake Mercer');
  fireEvent.change(add, { target: { value: 'cruz' } });
  fireEvent.click(title.getByRole('button', { name: 'Add' }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith({ title_pipelines: { belt: { next_challengers: ['blake', 'cruz'] } } }));
  fireEvent.click(title.getByRole('button', { name: 'Remove Blake Mercer' }));
  expect(onSave).toHaveBeenCalledWith({ title_pipelines: { belt: { next_challengers: [] } } });
});

it('says the title line is full at three challengers', () => {
  const plan = makePlan();
  plan.title_pipelines[0].next_challengers = [
    { id: 'blake', name: 'Blake Mercer' }, { id: 'cruz', name: 'Cruz Vela' }, { id: 'dax', name: 'Dax Hale' },
  ];
  renderTab(plan);
  expect(screen.getByText('The line is full (3 challengers).')).toBeDefined();
  expect(screen.queryByRole('combobox', { name: /Add challenger/ })).toBeNull();
});

it('sends back the whole storyline list when a feud is planned, inked or dropped', async () => {
  const { onSave } = renderTab();
  const feuds = within(screen.getByRole('region', { name: 'Planned feuds' }));
  // The cancelled one with a departed wrestler can't be kept; the one aimed at a past PPV loses its PPV.
  const kept = [
    { wrestler_ids: ['atlas', 'blake'], type: 'feud', status: 'penciled', target_ppv_id: 'summit' },
    { wrestler_ids: ['cruz', 'dax'], type: 'alliance', status: 'ink', target_ppv_id: null },
  ];

  fireEvent.click(within(feuds.getByRole('listitem', { name: 'Atlas Stone vs Blake Mercer' })).getByRole('button', { name: 'Ink it' }));
  expect(onSave).toHaveBeenLastCalledWith({ planned_storylines: [{ ...kept[0], status: 'ink' }, kept[1]] });

  fireEvent.click(within(feuds.getByRole('listitem', { name: 'Cruz Vela vs Dax Hale' })).getByRole('button', { name: 'Drop' }));
  expect(onSave).toHaveBeenLastCalledWith({ planned_storylines: [kept[0]] });
  expect(within(feuds.getByRole('listitem', { name: 'Cruz Vela vs Gone Guy' })).queryByRole('button')).toBeNull();

  fireEvent.change(feuds.getByRole('combobox', { name: 'First wrestler' }), { target: { value: 'eve' } });
  fireEvent.change(feuds.getByRole('combobox', { name: 'Second wrestler' }), { target: { value: 'dax' } });
  fireEvent.change(feuds.getByRole('combobox', { name: 'Storyline type' }), { target: { value: 'championship_chase' } });
  fireEvent.change(feuds.getByRole('combobox', { name: 'Aim at PPV' }), { target: { value: 'summit' } });
  fireEvent.click(feuds.getByRole('button', { name: 'Plan it' }));
  await waitFor(() => expect(onSave).toHaveBeenLastCalledWith({ planned_storylines: [...kept, {
    wrestler_ids: ['eve', 'dax'], type: 'championship_chase', status: 'penciled', target_ppv_id: 'summit',
  }] }));
});

it('keeps notes and statuses the server set when rebuilding storylines', () => {
  const plan = makePlan();
  plan.planned_storylines[1].wrestlers[1] = { id: 'dax', name: 'Dax Hale' };
  expect(storylinesForSave(plan, new Set(['atlas', 'blake', 'cruz', 'dax']))[1]).toEqual({
    wrestler_ids: ['cruz', 'dax'], type: 'betrayal', status: 'cancelled', notes: 'Planned betrayal', target_ppv_id: null,
  });
});

it('edits identity and goal, and redrafts only after a second press', async () => {
  const { onSave, onRegenerate } = renderTab();
  fireEvent.click(screen.getByRole('button', { name: 'Edit identity and goal' }));
  fireEvent.change(screen.getByRole('textbox', { name: 'Identity' }), { target: { value: 'Sports entertainment' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith({ identity: 'Sports entertainment', long_term_goal: 'Build a new top star' }));

  fireEvent.click(screen.getByRole('button', { name: 'Redraft plan' }));
  expect(onRegenerate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Redraft it' }));
  await waitFor(() => expect(onRegenerate).toHaveBeenCalledTimes(1));
});

it('tells a promoter with a short roster how many more to sign, and shows load errors with a retry', () => {
  renderTab(makePlan({ roster_size: 2, drift_warnings: [] }));
  expect(screen.getByText('You have 2 of the 4 wrestlers the plan needs. Sign more and it fills itself in.')).toBeDefined();
  expect(screen.queryByRole('region', { name: /Drift/ })).toBeNull();
  cleanup();

  const onRetry = vi.fn();
  render(<CreativeTab plan={null} error="Not allowed" saving={false} onSave={vi.fn()} onRegenerate={vi.fn()} onRetry={onRetry} />);
  expect(screen.getByRole('alert').textContent).toContain('Not allowed');
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(onRetry).toHaveBeenCalled();
});
