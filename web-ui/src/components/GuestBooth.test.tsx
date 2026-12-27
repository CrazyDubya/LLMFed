// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type GuestCall } from '../api/client';
import GuestBooth from './GuestBooth';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const call: GuestCall = { name: 'boss', score: 4.2, verdict: 'Put that on the highlight reel.', judge: 'rules',
  lines: [{ spot_index: 3, line: 'Ana flies!', score: 4.2, note: 'right on it' }] };

it('hands you the big moments and reads back the verdict', async () => {
  vi.spyOn(api, 'getBoothMoments').mockResolvedValue({ moments: [
    { spot_index: 1, is_finish: false, what: 'Ana: Lariat' }, { spot_index: 3, is_finish: true, what: 'Ana: Moonsault' }] });
  const send = vi.spyOn(api, 'takeTheBooth').mockResolvedValue(call);
  render(<GuestBooth matchId="m" guests={[{ ...call, score: 1.1 }]} canCall />);
  fireEvent.click(screen.getByRole('button', { name: 'Take the booth' }));
  fireEvent.change(await screen.findByLabelText('Ana: Moonsault (the finish)'), { target: { value: 'Ana flies!' } });
  fireEvent.click(screen.getByRole('button', { name: 'Hear the verdict' }));
  expect(await screen.findByText('4.2 of 5')).toBeDefined();
  expect(screen.queryByText('1.1 of 5')).toBeNull();
  expect(send).toHaveBeenCalledWith('m', [{ spot_index: 1, line: '' }, { spot_index: 3, line: 'Ana flies!' }]);
});

it('lets a watcher read the calls but not make one', () => {
  render(<GuestBooth matchId="m" guests={[call]} canCall={false} />);
  expect(screen.getByText('4.2 of 5')).toBeDefined();
  expect(screen.queryByRole('button')).toBeNull();
});
