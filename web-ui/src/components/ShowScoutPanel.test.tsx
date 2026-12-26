// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type ShowScouts } from '../api/client';
import ShowScoutPanel from './ShowScoutPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const view: ShowScouts = { cost: 1000, out: null, reports: [],
  shows: [{ show_id: 's', name: 'Riot', promotion: 'Apex', date: '2026-03-06' }],
  people: [{ wrestler_id: 'bo', name: 'Bo', hears: 80, spotted: 10 }] };

it('says how good a scout is before you send them', async () => {
  vi.spyOn(api, 'getShowScouts').mockResolvedValue(view);
  const send = vi.spyOn(api, 'sendShowScout').mockResolvedValue({ ...view,
    out: { status: 'out', show_id: 's', show: 'Riot', date: '2026-03-06', rival: 'Apex', who: 'Bo' } });
  render(<ShowScoutPanel federationId="f" />);
  fireEvent.change(await screen.findByLabelText('Show to scout'), { target: { value: 's' } });
  fireEvent.change(screen.getByLabelText('Who to send'), { target: { value: 'bo' } });
  expect(screen.getByText(/about 80%.*10% chance/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Send for $1,000' }));
  expect(await screen.findByText(/Bo will be in the crowd at Apex's Riot/)).toBeDefined();
  expect(send).toHaveBeenCalledWith('f', 's', 'bo');
});

it('reads the last report', async () => {
  vi.spyOn(api, 'getShowScouts').mockResolvedValue({ ...view, reports: [
    { status: 'back', show_id: 'o', show: 'Riot', date: '2026-02-27', rival: 'Apex', who: 'Bo', lines: ["They're running on fumes."] }] });
  render(<ShowScoutPanel federationId="f" />);
  expect(await screen.findByText("They're running on fumes.")).toBeDefined();
});
