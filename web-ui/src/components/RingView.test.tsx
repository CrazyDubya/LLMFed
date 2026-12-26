// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import RingView from './RingView';

afterEach(() => { cleanup(); vi.useRealTimers(); });
const spots = ['Lockup', 'Slam', 'The pin'].map((description, i) => ({ attacker: 'a', defender: 'b', move: '', move_type: 'power', description,
  reversed: false, is_near_fall: false, is_finisher: false, is_finish: i === 2, damage: 3 }));
const people = [{ id: 'a', name: 'Ana' }, { id: 'b', name: 'Bo' }];
const showing = (caption: string) => screen.getByRole('img', { name: caption });

it('plays through, pauses, steps and starts again', () => {
  vi.useFakeTimers();
  render(<RingView spots={spots} people={people} />);
  showing('The bell rings.');
  fireEvent.click(screen.getByRole('button', { name: 'Play' }));
  act(() => { vi.advanceTimersByTime(1300); });
  showing('Lockup');
  fireEvent.click(screen.getByRole('button', { name: 'Pause' }));
  act(() => { vi.advanceTimersByTime(9000); });
  showing('Lockup');
  fireEvent.change(screen.getByLabelText('Speed'), { target: { value: '2' } });
  fireEvent.click(screen.getByRole('button', { name: 'Play' }));
  for (let i = 0; i < 4; i++) act(() => { vi.advanceTimersByTime(550); });
  showing("Ana's hand is raised.");
  fireEvent.click(screen.getByRole('button', { name: 'Watch again' }));
  showing('The bell rings.');
  fireEvent.change(screen.getByLabelText('Where in the match'), { target: { value: '2' } });
  showing('Slam');
});

it('shows nothing without a match to show', () => {
  const { container } = render(<RingView spots={[]} people={people} />);
  expect(container.textContent).toBe('');
});
