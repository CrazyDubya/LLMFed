// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

it('renders expanded faction members with semantic column and row headers', () => {
  render(
    <FactionsTab
      worldId="world-1"
      roster={[]}
      stables={[{
        id: 's-1',
        name: 'The Wolfpack',
        alignment: 'heel',
        heat: 75,
        prestige: 60,
        cohesion: 80,
        members: [
          { wrestler_id: 'atlas', wrestler_name: 'Atlas Stone', role: 'leader', loyalty: 85, influence: 90, joined_date: '2026-01-01' },
          { wrestler_id: 'blake', wrestler_name: 'Blake Mercer', role: 'enforcer', loyalty: 55, influence: 65, joined_date: null },
        ],
      }]}
      stableMemberMap={{}}
      expandedStable="s-1"
      setExpandedStable={() => {}}
      showStableForm={false}
      setShowStableForm={() => {}}
      formData={{}}
      setFormData={() => {}}
      loadData={async () => {}}
      dayActionPending={false}
      dissolveStable={async () => {}}
      setError={() => {}}
    />,
  );

  const table = screen.getByRole('table', { name: 'The Wolfpack members' });
  const colHeaders = within(table).getAllByRole('columnheader');
  expect(colHeaders.map(h => h.textContent)).toEqual(['Member', 'Role', 'Loyalty', 'Influence', 'Joined']);
  expect(colHeaders.every(h => h.getAttribute('scope') === 'col')).toBe(true);
  const rowHeaders = within(table).getAllByRole('rowheader');
  expect(rowHeaders.map(h => h.textContent)).toEqual(['Atlas Stone', 'Blake Mercer']);
  expect(rowHeaders.every(h => h.getAttribute('scope') === 'row')).toBe(true);
});
