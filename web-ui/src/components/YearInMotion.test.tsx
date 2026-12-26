// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Motion } from '../api/client';
import YearInMotion from './YearInMotion';

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.useRealTimers(); });
const motion: Motion = { years: ['2027', '2026'], year: '2027', names: { a: 'Ana', b: 'Bo', r: 'Red' }, weeks: [
  { date: '2027-01-04', people: [['a', 80], ['b', 60]], promotions: [['r', 50]] },
  { date: '2027-01-11', people: [['b', 85], ['a', 70]], promotions: [['r', 55]] }] };
const place = (name: string) => screen.getByText(name).closest('li')!.style.transform;

it('plays the year from the start and lets somebody overtake', async () => {
  const get = vi.spyOn(api, 'getMotion').mockResolvedValue(motion);
  render(<YearInMotion worldId="w" />);
  expect(await screen.findByText('Week of 2027-01-11')).toBeDefined();
  expect(place('Bo')).toBe('translateY(0px)');
  vi.useFakeTimers();
  fireEvent.click(screen.getByRole('button', { name: 'Play' }));
  expect(screen.getByText('Week of 2027-01-04')).toBeDefined();
  expect(place('Ana')).toBe('translateY(0px)');
  act(() => { vi.advanceTimersByTime(450); });
  expect(place('Ana')).toBe('translateY(26px)');
  vi.useRealTimers();
  fireEvent.change(screen.getByLabelText('Whose race'), { target: { value: 'promotions' } });
  expect(screen.getByText('Red')).toBeDefined();
  fireEvent.change(screen.getByLabelText('Year'), { target: { value: '2026' } });
  expect(get).toHaveBeenLastCalledWith('w', '2026', expect.anything());
});
