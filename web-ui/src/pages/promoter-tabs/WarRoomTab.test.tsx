// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import WarRoomTab from './WarRoomTab';
import { api } from '../../api/client';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('shows Resolve control for climax storylines and submits resolution note', async () => {
  const loadData = vi.fn().mockResolvedValue(undefined);
  const advanceSpy = vi.spyOn(api, 'advanceStoryline').mockResolvedValue({
    id: 'sl-climax',
    world_id: 'w1',
    federation_id: 'fed-1',
    name: 'Title Showdown',
    storyline_type: 'championship_chase',
    status: 'resolved',
    description: 'Final battle.',
    heat: 92,
    start_date: '2026-01-01',
    end_date: '2026-02-15',
    resolution: 'Settled in the main event.',
    participants: [],
  });

  render(
    <MemoryRouter>
      <WarRoomTab
        roster={[]}
        stables={[]}
        managerBonds={[]}
        storylines={[
          {
            id: 'sl-climax',
            name: 'Title Showdown',
            storyline_type: 'championship_chase',
            status: 'climax',
            heat: 92,
          },
        ]}
        stableMemberMap={{}}
        managerMap={{}}
        loadData={loadData}
        setError={vi.fn()}
        setShowStableForm={vi.fn()}
        setShowManagerForm={vi.fn()}
        setShowStorylineForm={vi.fn()}
        setShowAssignForm={vi.fn()}
        setFormData={vi.fn()}
        setTab={vi.fn()}
      />
    </MemoryRouter>,
  );

  expect(screen.getByRole('link', { name: 'Title Showdown' }).getAttribute('href')).toBe('/feuds/sl-climax');
  expect(screen.getByText('Title Chase')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: 'Resolve' }));
  fireEvent.change(screen.getByPlaceholderText('How did this storyline end?'), {
    target: { value: 'Settled in the main event.' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Confirm Resolve' }));

  await waitFor(() => {
    expect(advanceSpy).toHaveBeenCalledWith('sl-climax', {
      status: 'resolved',
      resolution: 'Settled in the main event.',
    });
    expect(loadData).toHaveBeenCalled();
  });
});
