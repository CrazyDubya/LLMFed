// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../../api/client';
import RelationshipsTab from './RelationshipsTab';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const roster = [
  { id: 'client-1', name: 'Atlas Stone' },
  { id: 'rival-1', name: 'Blake Mercer' },
  { id: 'rival-2', name: 'Cole Vance' },
].map(w => ({ ...w, popularity: 60, alignment: 'heel', condition: 100, is_injured: false, is_npc: true }));

const managerBonds = [
  {
    id: 'bond-1',
    manager_id: 'mgr-1',
    manager_name: 'Paul Sterling',
    client_wrestler_id: 'client-1',
    client_name: 'Atlas Stone',
    role: 'manager',
    effectiveness: 88,
    specialization: 'mic',
    charisma_bonus: 10,
    heat_bonus: 15,
  },
];

function renderTab(setError = vi.fn()) {
  return render(
    <RelationshipsTab
      worldId="world-1"
      federationId="fed-1"
      roster={roster}
      managers={[]}
      managerBonds={managerBonds}
      managerMap={{ 'client-1': 'Paul Sterling' }}
      showManagerForm={false}
      setShowManagerForm={() => {}}
      showAssignForm={false}
      setShowAssignForm={() => {}}
      formData={{}}
      setFormData={() => {}}
      loadData={async () => {}}
      setError={setError}
    />,
  );
}

it('generates a manager promo with target and promo type, renders output, and dismisses it', async () => {
  const generatePromo = vi.spyOn(api, 'generateManagerPromo').mockResolvedValue({
    content: 'Blake Mercer is nothing but a stepping stone for Atlas Stone!',
    manager_name: 'Paul Sterling',
    client_name: 'Atlas Stone',
    target_name: 'Blake Mercer',
    promo_type: 'callout',
    quality_rating: 4.6,
    heat_generated: 58,
    archetype: 'scheming_manager',
  });
  const setError = vi.fn();

  renderTab(setError);

  fireEvent.click(screen.getByRole('button', { name: 'Promo' }));

  const targetSelect = screen.getByLabelText('Target Wrestler (optional)') as HTMLSelectElement;
  const optionNames = Array.from(targetSelect.options).map(o => o.textContent);
  expect(optionNames).toEqual(['No specific target', 'Blake Mercer', 'Cole Vance']);
  expect(optionNames).not.toContain('Atlas Stone');

  fireEvent.change(targetSelect, { target: { value: 'rival-1' } });
  fireEvent.change(screen.getByLabelText('Promo Type'), { target: { value: 'callout' } });
  fireEvent.click(screen.getByRole('button', { name: 'Generate Promo' }));

  await waitFor(() =>
    expect(screen.getByText(/Blake Mercer is nothing but a stepping stone for Atlas Stone!/i)).toBeDefined(),
  );
  expect(generatePromo).toHaveBeenCalledExactlyOnceWith('mgr-1', 'client-1', 'rival-1', 'callout');
  expect(screen.getByText('Quality: 4.6/5')).toBeDefined();
  expect(screen.getByText('Heat: +58')).toBeDefined();
  expect(setError).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button', { name: 'Dismiss promo' }));
  expect(screen.queryByText(/stepping stone/i)).toBeNull();
});

it('generates a manager promo without an optional target', async () => {
  const generatePromo = vi.spyOn(api, 'generateManagerPromo').mockResolvedValue({
    content: 'My client Atlas Stone is unstoppable!',
    manager_name: 'Paul Sterling',
    client_name: 'Atlas Stone',
    target_name: null,
    promo_type: 'in_ring',
    quality_rating: 4.1,
    heat_generated: 44,
    archetype: 'scheming_manager',
  });

  renderTab();

  fireEvent.click(screen.getByRole('button', { name: 'Promo' }));
  fireEvent.click(screen.getByRole('button', { name: 'Generate Promo' }));

  await waitFor(() => expect(screen.getByText(/My client Atlas Stone is unstoppable!/i)).toBeDefined());
  expect(generatePromo).toHaveBeenCalledExactlyOnceWith('mgr-1', 'client-1', undefined, 'in_ring');
});

it('surfaces API errors via setError when manager promo generation fails', async () => {
  vi.spyOn(api, 'generateManagerPromo').mockRejectedValue(new Error('Manager or client not found'));
  const setError = vi.fn();

  renderTab(setError);

  fireEvent.click(screen.getByRole('button', { name: 'Promo' }));
  fireEvent.click(screen.getByRole('button', { name: 'Generate Promo' }));

  await waitFor(() => expect(setError).toHaveBeenCalledWith('Manager or client not found'));
});
