// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type InterviewView, type PostMatchInterview } from '../api/client';
import PostMatchInterviewPanel from './PostMatchInterviewPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const view = (over: Partial<InterviewView> = {}): InterviewView => ({
  show_id: 's1',
  window_days: 7,
  call_targets: { w1: [{ id: 'w3', name: 'Cy Vale' }] },
  matches: [{
    match_id: 'm1', segment_id: 'g1', label: 'Ada Stone vs Bo Reyes', match_type: 'singles', winner_id: 'w1',
    speakers: [
      { id: 'w1', name: 'Ada Stone', alignment: 'face', result: 'won' },
      { id: 'w2', name: 'Bo Reyes', alignment: 'heel', result: 'lost' },
    ],
    interview: null, can_interview: true,
  }],
  ...over,
});

const done: PostMatchInterview = {
  id: 'i1', show_id: 's1', match_id: 'm1', wrestler_id: 'w1', wrestler_name: 'Ada Stone', call: 'call_out',
  target_wrestler_id: 'w3', target_name: 'Cy Vale', championship_name: null,
  content: 'Cy Vale, you are next. I want you on Monday.', content_score: 3.8, quality: 3.6,
  verdict_reason: 'Clear and personal.', written_by: 'player',
  outcome: "Ada Stone's challenge to Cy Vale is in the Locker Room", game_date: '2026-03-02',
};

it('drafts words, calls someone out and shows how the interview landed', async () => {
  vi.spyOn(api, 'getInterviews').mockResolvedValue(view());
  const draft = vi.spyOn(api, 'draftInterview').mockResolvedValue(
    { content: 'Cy Vale, I am coming for you next week, and nobody can stop it.', written_by: 'template' });
  const cut = vi.spyOn(api, 'cutInterview').mockResolvedValue({
    interview: done,
    ...view({ matches: [{ ...view().matches[0], interview: done, can_interview: false }] }),
  });
  render(<PostMatchInterviewPanel showId="s1" />);

  fireEvent.click(await screen.findByRole('button', { name: 'Interview' }));
  fireEvent.change(screen.getByLabelText('What they want'), { target: { value: 'call_out' } });
  const cutButton = screen.getByRole('button', { name: 'Cut the interview' }) as HTMLButtonElement;
  expect(cutButton.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Who to call out'), { target: { value: 'w3' } });
  fireEvent.click(screen.getByRole('button', { name: 'Write it for me' }));
  await waitFor(() => expect(draft).toHaveBeenCalledWith('s1',
    { match_id: 'm1', wrestler_id: 'w1', call: 'call_out', target_wrestler_id: 'w3' }));
  expect((screen.getByLabelText('Interview words') as HTMLTextAreaElement).value).toContain('Cy Vale');

  fireEvent.click(screen.getByRole('button', { name: 'Cut the interview' }));
  await waitFor(() => expect(cut).toHaveBeenCalled());
  expect(await screen.findByText(/Landed at 3.6 of 5/)).toBeDefined();
  expect(screen.getByText(/Called out Cy Vale\. Ada Stone's challenge to Cy Vale is in the Locker Room\./)).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Interview' })).toBeNull();
});

it('says when interviews for a match have closed and marks AI-written ones', async () => {
  vi.spyOn(api, 'getInterviews').mockResolvedValue(view({
    matches: [
      { ...view().matches[0], can_interview: false },
      { ...view().matches[0], match_id: 'm2', label: 'Main event', can_interview: false,
        interview: { ...done, match_id: 'm2', call: 'none', outcome: null, written_by: 'ai' } },
    ],
  }));
  render(<PostMatchInterviewPanel showId="s1" />);
  expect(await screen.findByText('Interviews for this match are closed.')).toBeDefined();
  expect(screen.getByText(/Written by AI\./)).toBeDefined();
});
