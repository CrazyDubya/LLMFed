// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import SpeakPromo from './SpeakPromo';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });
const heard = (text: string, isFinal = true) => ({ resultIndex: 0, results: [{ isFinal, 0: { transcript: text } }] });

it('writes down what you say and times it', () => {
  vi.useFakeTimers();
  let ear: any;
  vi.stubGlobal('webkitSpeechRecognition', function Ear() { ear = { start: vi.fn(), abort: vi.fn(), stop: () => ear.onend() }; return ear; });
  const onHeard = vi.fn();
  render(<SpeakPromo onHeard={onHeard} />);
  fireEvent.click(screen.getByRole('button', { name: 'Say it out loud' }));
  act(() => ear.onresult(heard('Bo, you smiled', false)));
  expect(screen.getByText('Bo, you smiled')).toBeDefined();
  act(() => { vi.advanceTimersByTime(500); ear.onresult(heard('Bo, you smiled.')); });
  act(() => { vi.advanceTimersByTime(4000); ear.onresult(heard(' Remember it. ')); });
  fireEvent.click(screen.getByRole('button', { name: 'Done talking' }));
  expect(onHeard).toHaveBeenCalledWith('Bo, you smiled. Remember it.', { seconds: 6, pauses: 1 });
});

it('says so when the browser or the microphone is not up to it', () => {
  const { unmount } = render(<SpeakPromo onHeard={vi.fn()} />);
  expect(screen.getByText(/can't take dictation/)).toBeDefined();
  unmount();
  let ear: any;
  vi.stubGlobal('SpeechRecognition', function Ear() { ear = { start: vi.fn(), abort: vi.fn() }; return ear; });
  render(<SpeakPromo onHeard={vi.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: 'Say it out loud' }));
  act(() => { ear.onerror({ error: 'not-allowed' }); ear.onend(); });
  expect(screen.getByRole('alert').textContent).toMatch(/switched off/);
});
