// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import CinematicPicker from './CinematicPicker';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('asks for a story and a place once it is switched on', async () => {
  const get = vi.spyOn(api, 'getCinematicOptions').mockResolvedValue({ shown_lately: 1,
    stories: [{ id: 'score', label: 'A score to settle', wants: 'hate', fit: 'a stretch' }, { id: 'chase', label: 'The chase', wants: 'charm', fit: 'a great fit' }],
    places: [{ id: 'arena', label: 'An empty arena', cost: 5000, suits: ['score'] }, { id: 'town', label: 'All over town', cost: 20000, suits: ['chase'] }] });
  const seen = vi.fn();
  function Host() {
    const [value, setValue] = useState<{ story: string; place: string } | null>(null);
    return <CinematicPicker showId="s" wrestlerIds={['a', 'b']} value={value} onChange={next => { seen(next); setValue(next); }} />;
  }
  render(<Host />);
  expect(get).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('checkbox', { name: /Film it off site/ }));
  fireEvent.change(await screen.findByLabelText('Story'), { target: { value: 'chase' } });
  fireEvent.change(screen.getByLabelText('Place'), { target: { value: 'town' } });
  expect(seen).toHaveBeenLastCalledWith({ story: 'chase', place: 'town' });
  expect(screen.getByText(/takes half a star off/)).toBeDefined();
  fireEvent.click(screen.getByRole('checkbox', { name: /Film it off site/ }));
  expect(seen).toHaveBeenLastCalledWith(null);
});
