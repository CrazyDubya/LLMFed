// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type MagazineIssue } from '../api/client';
import MagazinePanel from './MagazinePanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const issue: MagazineIssue = { month: '2026-03', title: 'Between the Ropes', number: 3,
  cover: { kind: 'champion', headline: 'Ana', line: 'The new World Title holder', stars: null, wrestler_id: 'a' },
  top: [{ rank: 1, wrestler_id: 'a', name: 'Ana', federation: 'Red', wins: 4, losses: 1, draws: 0, last: 3 }],
  interview: { wrestler_id: 'a', name: 'Ana', asked: [{ q: "What's next?", a: 'Work.' }] },
  letters: [{ from: 'Dee', text: 'More, please.' }], month_in_numbers: { shows: 9, title_changes: 1, signings: 2 } };

it('turns the pages and takes an older issue off the shelf', async () => {
  const get = vi.spyOn(api, 'getMagazine').mockResolvedValue({ months: ['2026-03', '2026-02'], issue });
  render(<MemoryRouter><MagazinePanel worldId="w" /></MemoryRouter>);
  expect(await screen.findByText('Between the Ropes, March 2026')).toBeDefined();
  const next = () => fireEvent.click(screen.getByRole('button', { name: 'Next page' }));
  next();
  expect(screen.getByText('up 2')).toBeDefined();
  next();
  expect(screen.getByText('“Work.”')).toBeDefined();
  next();
  expect(screen.getByText('More, please.')).toBeDefined();
  expect((screen.getByRole('button', { name: 'Next page' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Pick an issue'), { target: { value: '2026-02' } });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('w', '2026-02', expect.anything()));
});
