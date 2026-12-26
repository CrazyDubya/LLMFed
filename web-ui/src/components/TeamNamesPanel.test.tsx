// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type TeamNames } from '../api/client';
import TeamNamesPanel from './TeamNamesPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const view: TeamNames = {
  federation_id: 'f',
  teams: [{ team_id: 't1', name: 'Old Name', partners: ['Bram Vale', 'Silas Thorne'],
    suggestions: ['Heavy Artillery', 'The Chicago Connection', 'Thorne & Vale'] }],
};

it('renames a team with a suggestion or a name of your own', async () => {
  const get = vi.spyOn(api, 'getTeamNames').mockResolvedValue(view);
  const rename = vi.spyOn(api, 'renameTeam').mockResolvedValue({ team_id: 't1', name: 'x' });
  render(<TeamNamesPanel federationId="f" />);
  expect((await screen.findByTestId('team-name-row')).textContent).toContain('Old Name (Bram Vale & Silas Thorne)');
  fireEvent.click(screen.getByRole('button', { name: 'The Chicago Connection' }));
  await vi.waitFor(() => expect(rename).toHaveBeenCalledWith('f', 't1', 'The Chicago Connection'));
  const rename2 = screen.getByRole('button', { name: 'Rename' }) as HTMLButtonElement;
  expect(rename2.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('New name for Old Name'), { target: { value: 'Windy City Wreckers' } });
  fireEvent.click(rename2);
  await vi.waitFor(() => expect(rename).toHaveBeenCalledWith('f', 't1', 'Windy City Wreckers'));
  expect(get.mock.calls.length).toBeGreaterThanOrEqual(2);
});
