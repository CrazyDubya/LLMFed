// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CommentaryTeamResponse } from '../api/client';
import CommentaryBoothModal from './CommentaryBoothModal';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const boothResponse: CommentaryTeamResponse = {
  federation_id: 'fed-1',
  team: {
    pbp: { name: 'Dale Pruitt', style: 'measured' },
    color: { name: 'Rex Ashby', style: 'analytical', lean: 'heel' },
  },
  pbp_styles: ['measured', 'excitable', 'old-school'],
  color_styles: ['analytical', 'bombastic', 'dry'],
  leans: ['heel', 'face'],
};

it('loads the federation commentary booth and saves customized announcers', async () => {
  vi.spyOn(api, 'getCommentaryTeam').mockResolvedValue(boothResponse);
  const put = vi.spyOn(api, 'updateCommentaryTeam').mockResolvedValue({
    ...boothResponse,
    team: {
      pbp: { name: 'Vance Mercer', style: 'old-school' },
      color: { name: 'Bobby Briggs', style: 'bombastic', lean: 'face' },
    },
  });
  const onClose = vi.fn();
  const onSaved = vi.fn();

  render(<CommentaryBoothModal federationId="fed-1" open onClose={onClose} onSaved={onSaved} />);

  const pbpName = await screen.findByDisplayValue('Dale Pruitt');
  fireEvent.change(pbpName, { target: { value: 'Vance Mercer' } });
  fireEvent.change(screen.getByDisplayValue('Rex Ashby'), { target: { value: 'Bobby Briggs' } });
  fireEvent.change(screen.getByLabelText('Lean'), { target: { value: 'face' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save booth' }));

  await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put).toHaveBeenCalledWith('fed-1', {
    pbp: { name: 'Vance Mercer', style: 'measured' },
    color: { name: 'Bobby Briggs', style: 'analytical', lean: 'face' },
  });
  expect(onSaved).toHaveBeenCalledTimes(1);
  expect(onClose).toHaveBeenCalledTimes(1);
});
