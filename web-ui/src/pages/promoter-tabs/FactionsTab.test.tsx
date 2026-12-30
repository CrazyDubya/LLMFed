// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { MemoryRouter } from 'react-router';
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

function makeRoster() {
  return [
    { id: 'atlas', name: 'Atlas Stone' },
    { id: 'blake', name: 'Blake Mercer' },
    { id: 'cole', name: 'Cole Vance' },
  ].map(w => ({ ...w, popularity: 50, alignment: 'heel', condition: 100, is_injured: false, is_npc: true }));
}

function makeStable(memberCount: 2 | 3 = 3) {
  const members = [
    { wrestler_id: 'atlas', wrestler_name: 'Atlas Stone', role: 'leader', loyalty: 80, influence: 90, joined_date: '2026-01-01' },
    { wrestler_id: 'blake', wrestler_name: 'Blake Mercer', role: 'member', loyalty: 65, influence: 55, joined_date: '2026-01-01' },
    ...(memberCount === 3
      ? [{ wrestler_id: 'cole', wrestler_name: 'Cole Vance', role: 'recruit', loyalty: 50, influence: 30, joined_date: '2026-01-05' }]
      : []),
  ];
  return {
    id: 'stable-1',
    name: 'The Syndicate',
    short_name: 'SYN',
    alignment: 'heel',
    catchphrase: 'We run this house',
    group_finisher_name: 'Hostile Takeover',
    heat: 75,
    prestige: 60,
    cohesion: 82,
    members,
  };
}

it('updates member roles, guards sole leader demotion, and surfaces role errors', async () => {
  const updateRole = vi.spyOn(api, 'updateStableMemberRole')
    .mockResolvedValueOnce({ wrestler_id: 'blake', role: 'enforcer' })
    .mockRejectedValueOnce(new Error('Role update failed'));
  const loadData = vi.fn(async () => {});
  const setError = vi.fn();

  render(
    <FactionsTab
      worldId="world-1"
      roster={makeRoster()}
      stables={[makeStable(3)]}
      stableMemberMap={{}}
      expandedStable="stable-1"
      setExpandedStable={() => {}}
      showStableForm={false}
      setShowStableForm={() => {}}
      formData={{}}
      setFormData={() => {}}
      loadData={loadData}
      dayActionPending={false}
      dissolveStable={async () => {}}
      setError={setError}
    />, { wrapper: MemoryRouter },
  );

  const leaderSelect = screen.getByLabelText('Role for Atlas Stone') as HTMLSelectElement;
  expect(leaderSelect.disabled).toBe(true);

  const memberSelect = screen.getByLabelText('Role for Blake Mercer') as HTMLSelectElement;
  expect(memberSelect.disabled).toBe(false);

  fireEvent.change(memberSelect, { target: { value: 'enforcer' } });
  await waitFor(() => expect(loadData).toHaveBeenCalledTimes(1));
  expect(updateRole).toHaveBeenCalledWith('stable-1', 'blake', 'enforcer');

  fireEvent.change(memberSelect, { target: { value: 'mouthpiece' } });
  await waitFor(() => expect(setError).toHaveBeenCalledWith('Role update failed'));
});

it('removes a member and warns/clears expandedStable when removing from a 2-member stable', async () => {
  const removeMember = vi.spyOn(api, 'removeStableMember').mockResolvedValue(undefined);
  const loadData = vi.fn(async () => {});
  const setExpandedStable = vi.fn();

  const { rerender } = render(
    <FactionsTab
      worldId="world-1"
      roster={makeRoster()}
      stables={[makeStable(3)]}
      stableMemberMap={{}}
      expandedStable="stable-1"
      setExpandedStable={setExpandedStable}
      showStableForm={false}
      setShowStableForm={() => {}}
      formData={{}}
      setFormData={() => {}}
      loadData={loadData}
      dayActionPending={false}
      dissolveStable={async () => {}}
      setError={() => {}}
    />, { wrapper: MemoryRouter },
  );

  const removeButtons = screen.getAllByRole('button', { name: 'Remove' });
  fireEvent.click(removeButtons[1]);
  expect(screen.getByText('Remove Blake Mercer from The Syndicate?')).toBeDefined();
  fireEvent.click(screen.getByRole('group', { name: 'Confirm' }).querySelectorAll('button')[0]);
  await waitFor(() => expect(loadData).toHaveBeenCalledTimes(1));
  expect(removeMember).toHaveBeenCalledWith('stable-1', 'blake');
  expect(setExpandedStable).not.toHaveBeenCalled();

  rerender(
    <FactionsTab
      worldId="world-1"
      roster={makeRoster()}
      stables={[makeStable(2)]}
      stableMemberMap={{}}
      expandedStable="stable-1"
      setExpandedStable={setExpandedStable}
      showStableForm={false}
      setShowStableForm={() => {}}
      formData={{}}
      setFormData={() => {}}
      loadData={loadData}
      dayActionPending={false}
      dissolveStable={async () => {}}
      setError={() => {}}
    />,
  );

  const twoMemberRemoveButtons = screen.getAllByRole('button', { name: 'Remove' });
  fireEvent.click(twoMemberRemoveButtons[1]);
  expect(screen.getByText(/will dissolve The Syndicate/i)).toBeDefined();
  fireEvent.click(screen.getByRole('group', { name: 'Confirm' }).querySelectorAll('button')[0]);
  await waitFor(() => expect(loadData).toHaveBeenCalledTimes(2));
  expect(setExpandedStable).toHaveBeenCalledWith(null);
});

it('edits stable details inline and reloads data', async () => {
  const updateStable = vi.spyOn(api, 'updateStable').mockResolvedValue({});
  const loadData = vi.fn(async () => {});
  const setError = vi.fn();

  render(
    <FactionsTab
      worldId="world-1"
      roster={makeRoster()}
      stables={[makeStable(3)]}
      stableMemberMap={{}}
      expandedStable="stable-1"
      setExpandedStable={() => {}}
      showStableForm={false}
      setShowStableForm={() => {}}
      formData={{}}
      setFormData={() => {}}
      loadData={loadData}
      dayActionPending={false}
      dissolveStable={async () => {}}
      setError={setError}
    />, { wrapper: MemoryRouter },
  );

  fireEvent.click(screen.getByRole('button', { name: 'Edit Faction' }));
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'New Syndicate' } });
  fireEvent.change(screen.getByLabelText('Short Name'), { target: { value: 'NS' } });
  fireEvent.change(screen.getByLabelText('Alignment'), { target: { value: 'face' } });
  fireEvent.change(screen.getByLabelText('Catchphrase'), { target: { value: 'Stand together' } });
  fireEvent.change(screen.getByLabelText('Group Finisher'), { target: { value: 'Final Curtain' } });

  fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
  await waitFor(() => expect(loadData).toHaveBeenCalledTimes(1));
  expect(updateStable).toHaveBeenCalledExactlyOnceWith('stable-1', {
    name: 'New Syndicate',
    short_name: 'NS',
    alignment: 'face',
    catchphrase: 'Stand together',
    group_finisher_name: 'Final Curtain',
  });
  expect(screen.queryByRole('button', { name: 'Save Changes' })).toBeNull();
  expect(setError).not.toHaveBeenCalled();
});

it('links faction member names to their wrestler pages', () => {
  render(
      <FactionsTab
        worldId="world-1"
        roster={[]}
        stables={[{
          id: 'st-1',
          name: 'The Wolfpack',
          alignment: 'heel',
          heat: 70,
          prestige: 60,
          cohesion: 80,
          members: [{ wrestler_id: 'atlas', wrestler_name: 'Atlas Stone', role: 'leader', loyalty: 90, influence: 80 }],
        }]}
        stableMemberMap={{}}
        expandedStable="st-1"
        setExpandedStable={() => {}}
        showStableForm={false}
        setShowStableForm={() => {}}
        formData={{}}
        setFormData={() => {}}
        loadData={async () => {}}
        dayActionPending={false}
        dissolveStable={async () => {}}
        setError={() => {}}
      />
    , { wrapper: MemoryRouter },
  );
  expect(screen.getByRole('link', { name: 'Atlas Stone' }).getAttribute('href')).toBe('/wrestlers/atlas');
});
