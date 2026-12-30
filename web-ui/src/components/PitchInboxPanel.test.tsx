// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import PitchInboxPanel from './PitchInboxPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const pitch = {
  id: 'p1', wrestler_id: 'w9', wrestler_name: 'Ace', move_date: '2027-03-01',
  gimmick_name: 'Night Shift', archetype: 'silent_assassin', alignment: 'heel', pitch: 'Only after midnight.',
};

it('shows nothing with no pitches waiting', async () => {
  vi.spyOn(api, 'getPitchInbox').mockResolvedValue({ pitches: [] });
  const { container } = renderWithQuery(<PitchInboxPanel worldId="x" />);
  await waitFor(() => expect(api.getPitchInbox).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('approves a pitch', async () => {
  vi.spyOn(api, 'getPitchInbox').mockResolvedValue({ pitches: [pitch] });
  const decide = vi.spyOn(api, 'decidePitch').mockResolvedValue({ pitches: [] });
  renderWithQuery(<PitchInboxPanel worldId="x" />);
  expect(await screen.findByText('Only after midnight.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Approve Night Shift' }));
  await waitFor(() => expect(decide).toHaveBeenCalledWith('x', 'p1', true));
  await waitFor(() => expect(screen.queryByText('Character pitches')).toBeNull());
});
