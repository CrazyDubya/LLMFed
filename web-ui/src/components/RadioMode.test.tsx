// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import RadioMode from './RadioMode';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const spot = (description: string) => ({ description, is_near_fall: false, is_finisher: false, is_finish: true, highlight_tier: 3 });

it('shows nothing where the browser cannot speak', () => {
  const { container } = render(<RadioMode spots={[spot('Pin!')]} booth={null} />);
  expect(container.textContent).toBe('');
});

it('speaks the lines in order, pauses, carries on and stops at the end', () => {
  const said: { text: string; onstart?: () => void; onend?: () => void }[] = [];
  const synth = { speak: vi.fn(u => said.push(u)), cancel: vi.fn(() => { said.length = 0; }), getVoices: () => [] };
  vi.stubGlobal('speechSynthesis', synth);
  vi.stubGlobal('SpeechSynthesisUtterance', class { text: string; constructor(text: string) { this.text = text; } });
  render(<RadioMode spots={[spot('One'), spot('Two')]} booth={null} />);
  fireEvent.click(screen.getByRole('button', { name: 'Listen on the radio' }));
  expect(said.map(u => u.text)).toEqual(['One', 'Two']);
  act(() => said[1].onstart?.());
  expect(screen.getByText(/Two/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Pause the radio' }));
  fireEvent.click(screen.getByRole('button', { name: 'Carry on listening' }));
  expect(said.map(u => u.text)).toEqual(['Two']);
  act(() => said[0].onend?.());
  expect(screen.getByRole('button', { name: 'Listen on the radio' })).toBeDefined();
});
