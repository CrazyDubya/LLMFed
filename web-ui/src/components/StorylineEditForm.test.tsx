// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import StorylineEditForm from './StorylineEditForm';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('normalizes legacy title_chase, preserves roles, and validates participant count', async () => {
  const onSave = vi.fn().mockResolvedValue(undefined);
  render(
    <StorylineEditForm
      initial={{
        name: 'Old Feud',
        storyline_type: 'title_chase',
        description: 'Original',
        planned_blowoff: 'PPV match',
        participants: [
          { wrestler_id: 'w1', wrestler_name: 'Ace', role: 'protagonist' },
          { wrestler_id: 'w2', wrestler_name: 'Brute', role: 'antagonist' },
        ],
      }}
      roster={[
        { id: 'w1', name: 'Ace', alignment: 'face' },
        { id: 'w2', name: 'Brute', alignment: 'heel' },
        { id: 'w3', name: 'Viper', alignment: 'heel' },
      ]}
      onSave={onSave}
      onCancel={vi.fn()}
    />,
  );

  // Type dropdown should be pre-selected with canonical championship_chase
  const select = screen.getByLabelText('Type') as HTMLSelectElement;
  expect(select.value).toBe('championship_chase');

  // Uncheck w2 -> only 1 wrestler selected -> validation error
  fireEvent.click(screen.getByLabelText('Brute (heel)'));
  fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
  expect(screen.getByRole('alert').textContent).toContain('Select at least 2 wrestlers');
  expect(onSave).not.toHaveBeenCalled();

  // Select w3 and update name/blowoff
  fireEvent.click(screen.getByLabelText('Viper (heel)'));
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'New Title Chase' } });
  fireEvent.change(screen.getByLabelText('Planned Blowoff'), { target: { value: 'Cage Match' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));

  await waitFor(() => {
    expect(onSave).toHaveBeenCalledWith({
      name: 'New Title Chase',
      storyline_type: 'championship_chase',
      description: 'Original',
      planned_blowoff: 'Cage Match',
      participants: [
        { wrestler_id: 'w1', role: 'protagonist' },
        { wrestler_id: 'w3' },
      ],
    });
  });
});
