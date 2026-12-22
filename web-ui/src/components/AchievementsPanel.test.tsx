// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Achievements } from '../api/client';
import AchievementsPanel from './AchievementsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const view: Achievements = {
  federation_id: 'f', has_achievements: true, earned: 2, total: 4,
  achievements: [
    { key: 'opening_night', name: 'Opening night', how: 'Run your first show.', earned: true, earned_on: '2026-01-10', progress: [1, 1] },
    { key: 'star_maker', name: 'Star maker', how: 'Reach 90 popularity.', earned: true, earned_on: null, progress: null },
    { key: 'ten_shows', name: 'On the road', how: 'Run 10 shows.', earned: false, earned_on: null, progress: [4, 10] },
    { key: 'classic', name: 'A classic', how: 'A 4.75-star match.', earned: false, earned_on: null, progress: null },
  ],
};

it('shows earned achievements and, on request, progress toward the rest', async () => {
  vi.spyOn(api, 'getAchievements').mockResolvedValue(view);
  render(<AchievementsPanel federationId="f" />);
  const earned = await screen.findAllByTestId('achievement-earned');
  expect(earned.map(e => e.textContent)).toEqual(['Opening night · 2026-01-10', 'Star maker']);
  expect(screen.getByText('(2 of 4)')).toBeDefined();
  expect(screen.queryAllByTestId('achievement-open')).toHaveLength(0);
  fireEvent.click(screen.getByRole('button', { name: 'Show what is left' }));
  const open = screen.getAllByTestId('achievement-open');
  expect(open[0].textContent).toBe('On the road: Run 10 shows. (4 of 10)');
});

it('shows nothing for an AI-run promotion', async () => {
  const get = vi.spyOn(api, 'getAchievements').mockResolvedValue({ ...view, has_achievements: false, achievements: [] });
  const { container } = render(<AchievementsPanel federationId="f" />);
  await vi.waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
