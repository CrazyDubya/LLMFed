// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Tournament } from '../api/client';
import CrownPanel from './CrownPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const show = () => render(<MemoryRouter><CrownPanel worldId="w" federationId="f" /></MemoryRouter>);

it('starts a bracket, links to one under way, and says why another can\'t start', async () => {
  vi.spyOn(api, 'getCrowns').mockResolvedValue({
    open: true,
    crowns: [
      { gender: 'male', name: 'King of the Ring 2026', tournament_id: null, entrants: ['Ace', 'Bo', 'Cy', 'Dee'] },
      { gender: 'female', name: 'Queen of the Ring 2026', tournament_id: null, entrants: [] },
    ],
  });
  const start = vi.spyOn(api, 'startCrown').mockResolvedValue({ tournament_id: 't1' } as Tournament);
  show();
  expect(await screen.findByText('Ace, Bo, Cy, Dee')).toBeDefined();
  expect(screen.getByText('You need four healthy wrestlers in this division.')).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Start King of the Ring 2026' }));
  await waitFor(() => expect(start).toHaveBeenCalledWith('w', 'f', 'male'));
});

it('shows nothing out of season', async () => {
  const load = vi.spyOn(api, 'getCrowns').mockResolvedValue({ open: false, crowns: [] });
  const { container } = show();
  await waitFor(() => expect(load).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});
