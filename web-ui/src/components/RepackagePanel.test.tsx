// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import RepackagePanel from './RepackagePanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const roster = [{ id: 'a', name: 'Ace', alignment: 'face' }];

it('sends the new name, alignment and character, then says what changed', async () => {
  const call = vi.spyOn(api, 'repackageWrestler').mockResolvedValue({
    wrestler_id: 'a', old_name: 'Ace', name: 'The Reaper', alignment: 'heel', archetype: 'monster_heel',
    popularity_before: 80, popularity: 71,
  });
  const onDone = vi.fn();
  render(<RepackagePanel federationId="f" roster={roster} onDone={onDone} />);
  fireEvent.change(screen.getByLabelText('Wrestler'), { target: { value: 'a' } });
  fireEvent.change(screen.getByLabelText('New ring name'), { target: { value: ' The Reaper ' } });
  fireEvent.change(screen.getByLabelText('Character'), { target: { value: 'monster_heel' } });
  fireEvent.click(screen.getByRole('button', { name: 'Repackage' }));
  expect(await screen.findByRole('status')).toHaveProperty('textContent',
    'Ace is now The Reaper, a monster heel (heel). Popularity 80 to 71; their next match gives a fresh-start pop.');
  expect(call).toHaveBeenCalledWith('f', 'a', { alignment: 'heel', name: 'The Reaper', archetype: 'monster_heel' });
  expect(onDone).toHaveBeenCalled();
});

it('shows why a repackage was refused', async () => {
  vi.spyOn(api, 'repackageWrestler').mockRejectedValue(new Error('Ace was repackaged 10 days ago; wait 80 more.'));
  render(<RepackagePanel federationId="f" roster={roster} onDone={() => undefined} />);
  fireEvent.change(screen.getByLabelText('Wrestler'), { target: { value: 'a' } });
  fireEvent.click(screen.getByRole('button', { name: 'Repackage' }));
  expect(await screen.findByText('Ace was repackaged 10 days ago; wait 80 more.')).toBeDefined();
});
