// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../../api/client';
import FactionsTab from './FactionsTab';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('requires the leader and a distinct additional founding member', async () => {
  const createStable = vi.spyOn(api, 'createStable').mockResolvedValue({});
  const roster = [
    { id: 'atlas', name: 'Atlas Stone' },
    { id: 'blake', name: 'Blake Mercer' },
  ].map(w => ({ ...w, popularity: 50, alignment: 'heel', condition: 100, is_injured: false, is_npc: true }));

  function Form() {
    const [formData, setFormData] = useState({});
    const [showStableForm, setShowStableForm] = useState(true);
    return (
      <FactionsTab
        worldId="world-1"
        roster={roster}
        stables={[]}
        stableMemberMap={{}}
        expandedStable={null}
        setExpandedStable={() => {}}
        showStableForm={showStableForm}
        setShowStableForm={setShowStableForm}
        formData={formData}
        setFormData={setFormData}
        loadData={async () => {}}
        dayActionPending={false}
        dissolveStable={async () => {}}
        setError={() => {}}
      />
    );
  }

  render(<Form />);
  fireEvent.change(screen.getByPlaceholderText('The Wolfpack'), { target: { value: 'The Wolfpack' } });
  const leader = screen.getByRole('option', { name: 'Select leader...' }).closest('select');
  if (!leader) throw new Error('Leader picker not found');
  screen.getByRole('group', { name: 'Additional members' });
  const submit = screen.getByRole('button', { name: 'Create Faction' }) as HTMLButtonElement;

  fireEvent.change(leader, { target: { value: 'atlas' } });
  expect(submit.disabled).toBe(true);
  expect(screen.getByText(/at least 2 founding members: the leader and at least one additional member/i)).toBeDefined();
  fireEvent.click(submit);
  expect(createStable).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('checkbox', { name: 'Blake Mercer' }));
  expect(submit.disabled).toBe(false);
  fireEvent.change(leader, { target: { value: 'blake' } });
  expect(submit.disabled).toBe(true);

  expect(screen.queryByRole('checkbox', { name: 'Blake Mercer' })).toBeNull();
  fireEvent.click(screen.getByRole('checkbox', { name: 'Atlas Stone' }));
  expect(submit.disabled).toBe(false);
  fireEvent.click(submit);
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Create Faction' })).toBeNull());
  expect(createStable).toHaveBeenCalledExactlyOnceWith('world-1', expect.objectContaining({
    leader_id: 'blake',
    founding_member_ids: ['blake', 'atlas'],
  }));
});

it('supports keyboard disclosure and ARIA semantics for faction cards and form toggle', async () => {
  const user = userEvent.setup();
  const roster = [
    { id: 'atlas', name: 'Atlas Stone' },
    { id: 'blake', name: 'Blake Mercer' },
    { id: 'cora', name: 'Cora Vance' },
  ].map(w => ({ ...w, popularity: 60, alignment: 'heel', condition: 100, is_injured: false, is_npc: true }));

  const stables = [
    {
      id: 'stable-1',
      name: 'The Syndicate',
      short_name: 'SYN',
      alignment: 'heel',
      heat: 82,
      prestige: 75,
      cohesion: 70,
      catchphrase: 'We run this ring.',
      members: [
        { wrestler_id: 'atlas', wrestler_name: 'Atlas Stone', role: 'leader', loyalty: 85, influence: 90, joined_date: '2026-01-01' },
      ],
    },
    {
      id: 'stable-2',
      name: 'Iron Brotherhood',
      alignment: 'face',
      heat: 65,
      prestige: 60,
      cohesion: 55,
      members: [
        { wrestler_id: 'blake', wrestler_name: 'Blake Mercer', role: 'leader', loyalty: 75, influence: 80, joined_date: '2026-01-05' },
      ],
    },
  ];

  function Harness() {
    const [expandedStable, setExpandedStable] = useState<string | null>(null);
    const [showStableForm, setShowStableForm] = useState(false);
    const [formData, setFormData] = useState({});
    return (
      <FactionsTab
        worldId="world-1"
        roster={roster}
        stables={stables}
        stableMemberMap={{
          atlas: { stableName: 'The Syndicate', role: 'leader' },
          blake: { stableName: 'Iron Brotherhood', role: 'leader' },
        }}
        expandedStable={expandedStable}
        setExpandedStable={setExpandedStable}
        showStableForm={showStableForm}
        setShowStableForm={setShowStableForm}
        formData={formData}
        setFormData={setFormData}
        loadData={async () => {}}
        dayActionPending={false}
        dissolveStable={async () => {}}
        setError={() => {}}
      />
    );
  }

  render(<Harness />);

  // Form Faction toggle button has type="button", aria-expanded, and aria-controls
  const formToggle = screen.getByRole('button', { name: 'Form Faction' });
  expect(formToggle.getAttribute('type')).toBe('button');
  expect(formToggle.getAttribute('aria-expanded')).toBe('false');
  const formPanelId = formToggle.getAttribute('aria-controls');
  expect(formPanelId).toBeTruthy();
  expect(document.getElementById(formPanelId!)).toBeNull();

  await user.tab();
  expect(document.activeElement).toBe(formToggle);

  await user.keyboard('{Enter}');
  expect(formToggle.getAttribute('aria-expanded')).toBe('true');
  expect(document.getElementById(formPanelId!)).not.toBeNull();
  expect(screen.getByRole('button', { name: 'Create Faction' }).getAttribute('type')).toBe('button');

  await user.keyboard(' ');
  expect(formToggle.getAttribute('aria-expanded')).toBe('false');
  expect(document.getElementById(formPanelId!)).toBeNull();

  // Faction card disclosure buttons live inside h3 headings with ARIA attributes
  const syndicateBtn = screen.getByRole('button', { name: 'The Syndicate' });
  const brotherhoodBtn = screen.getByRole('button', { name: 'Iron Brotherhood' });

  expect(syndicateBtn.getAttribute('type')).toBe('button');
  expect(syndicateBtn.closest('h3')).not.toBeNull();
  expect(syndicateBtn.getAttribute('aria-expanded')).toBe('false');
  const syndicatePanelId = syndicateBtn.getAttribute('aria-controls');
  expect(syndicatePanelId).toBe('faction-panel-stable-1');
  expect(document.getElementById(syndicatePanelId!)).toBeNull();

  expect(brotherhoodBtn.getAttribute('type')).toBe('button');
  expect(brotherhoodBtn.closest('h3')).not.toBeNull();
  expect(brotherhoodBtn.getAttribute('aria-expanded')).toBe('false');
  const brotherhoodPanelId = brotherhoodBtn.getAttribute('aria-controls');
  expect(brotherhoodPanelId).toBe('faction-panel-stable-2');

  // Decorative arrows are hidden from assistive technology
  const arrows = screen.getAllByText('\u25BC');
  expect(arrows).toHaveLength(2);
  for (const arrow of arrows) {
    expect(arrow.getAttribute('aria-hidden')).toBe('true');
  }

  // Tab to first faction button and expand with Enter
  await user.tab();
  expect(document.activeElement).toBe(syndicateBtn);

  await user.keyboard('{Enter}');
  expect(syndicateBtn.getAttribute('aria-expanded')).toBe('true');
  const syndicatePanel = document.getElementById(syndicatePanelId!);
  expect(syndicatePanel).not.toBeNull();
  expect(syndicatePanel!.textContent).toContain('Atlas Stone');
  expect(screen.getByRole('button', { name: 'Add' }).getAttribute('type')).toBe('button');

  // Collapse with Space
  await user.keyboard(' ');
  expect(syndicateBtn.getAttribute('aria-expanded')).toBe('false');
  expect(document.getElementById(syndicatePanelId!)).toBeNull();

  // Expand with Space, then Tab to second faction card and switch with Enter
  await user.keyboard(' ');
  expect(syndicateBtn.getAttribute('aria-expanded')).toBe('true');

  // Tab past expanded controls (Add member select, Add button, Dissolve button) to second card
  await user.tab();
  await user.tab();
  await user.tab();
  await user.tab();
  expect(document.activeElement).toBe(brotherhoodBtn);

  await user.keyboard('{Enter}');
  expect(brotherhoodBtn.getAttribute('aria-expanded')).toBe('true');
  expect(syndicateBtn.getAttribute('aria-expanded')).toBe('false');
  expect(document.getElementById(syndicatePanelId!)).toBeNull();
  const brotherhoodPanel = document.getElementById(brotherhoodPanelId!);
  expect(brotherhoodPanel).not.toBeNull();
  expect(brotherhoodPanel!.textContent).toContain('Blake Mercer');
});
