// @vitest-environment jsdom
import { cleanup, screen } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import FanMailPanel from './FanMailPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('shows the letters fans sent this wrestler', async () => {
  const getNews = vi.spyOn(api, 'getNews').mockResolvedValue([{
    id: 'mail-1', headline: 'Fan mail for Me', category: 'fan_mail', game_date: '2026-03-08',
    body: 'Saw you at Spring Slam. Unreal.\n\nKeep going after Atlas Stone!', is_kayfabe: false,
    source: 'Fan Mail', related_entities: ['me', 'match-1'],
  }]);
  renderWithQuery(<FanMailPanel worldId="w" wrestlerId="me" dayKey="2026-03-08" />);
  expect(await screen.findByText('Saw you at Spring Slam. Unreal.')).toBeDefined();
  expect(screen.getByText('Keep going after Atlas Stone!')).toBeDefined();
  expect(getNews).toHaveBeenCalledWith('w', { category: 'fan_mail', entityId: 'me', limit: 5 }, expect.anything());
});

it('says how to get fan mail when there is none', async () => {
  vi.spyOn(api, 'getNews').mockResolvedValue([]);
  renderWithQuery(<FanMailPanel worldId="w" wrestlerId="me" />);
  expect(await screen.findByText(/No letters yet/)).toBeDefined();
});
