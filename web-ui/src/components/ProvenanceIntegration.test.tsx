// @vitest-environment jsdom
import { renderWithQuery as render } from '../test/query';
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import AwayDigestPanel from './AwayDigestPanel';
import BackstagePanel from './BackstagePanel';
import BookerTalkPanel from './BookerTalkPanel';
import CareerSoFar from './CareerSoFar';
import RivalsPanel from './RivalsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('shows AI and Template provenance on CareerSoFar memories', async () => {
  vi.spyOn(api, 'getWrestlerCareer').mockResolvedValue({
    wrestler_id: 'w1',
    name: 'Ace',
    record: { wins: 5, losses: 1, draws: 0, matches: 6 },
    years: [
      { id: 'y1', tier: 2, label: '2026', period_start: '', period_end: '', summary: 'Breakout year.', salient: {}, source: 'llm' },
    ],
    months: [
      { id: 'm1', tier: 1, label: 'May 2026', period_start: '', period_end: '', summary: 'Won two bouts.', salient: {}, source: 'template' },
    ],
  });
  render(<CareerSoFar wrestlerId="w1" />);
  await screen.findByText('Breakout year.');
  const badges = screen.getAllByTestId('provenance-badge');
  expect(badges.map(b => b.textContent)).toEqual(['Written by AI', 'Template']);
});

it('shows AI provenance on BookerTalkPanel replies', async () => {
  vi.spyOn(api, 'getBookerTalks').mockResolvedValue({
    can_talk: false,
    blocked_by: 'Cooldown',
    asks: ['match'],
    max_chars: 300,
    roster: [],
    titles: [],
    talks: [{
      id: 't1',
      talk_date: '2026-05-14',
      ask: 'match',
      ask_text: 'a match',
      target_name: null,
      title_name: null,
      words: 'Put me in.',
      pitch_score: null,
      status: 'granted',
      answered: true,
      reply: 'You got it, kid.',
      voiced_by_ai: true,
      booker: 'Iron Crown',
      booker_is_player: false,
    }],
  });
  render(<BookerTalkPanel worldId="w1" wrestlerId="wr1" />);
  await screen.findByText(/You got it, kid\./);
  expect(screen.getByTestId('provenance-badge').textContent).toBe('Written by AI');
});

it('shows provenance on BackstagePanel replies', async () => {
  vi.spyOn(api, 'getFederationTalks').mockResolvedValue({
    federation_id: 'f1',
    cooldown_days: 7,
    game_date: '2026-05-14',
    roster: [],
    titles: [],
    talks: [{
      id: 'bt1',
      wrestler_id: 'wr1',
      wrestler_name: 'Thorne',
      approach: 'praise',
      words: null,
      reply: 'Appreciate the nod, boss.',
      voiced_by_ai: true,
      outcome: 'lifted',
      outcome_label: 'Morale lifted',
      morale_change: 5,
      grievance: null,
      talk_date: '2026-05-14',
      promise_kind: null,
      promise_deadline: null,
      promise_status: null,
      promise_closed_date: null,
      championship_id: null,
      championship_name: null,
    }],
  });
  render(<BackstagePanel federationId="f1" />);
  await screen.findByText(/Appreciate the nod, boss\./);
  expect(screen.getByTestId('provenance-badge').textContent).toBe('Written by AI');
});

it('shows provenance on RivalsPanel last talk', async () => {
  vi.spyOn(api, 'getRivals').mockResolvedValue({
    game_date: '2026-05-14',
    approaches: ['respect'],
    responses: ['ignore'],
    max_invaders: 2,
    roster: [],
    invasions: [],
    rivals: [{
      federation_id: 'rf1',
      federation_name: 'Titan Pro',
      short_name: 'TPW',
      mood: 'Cold',
      regard: -10,
      promoter: { name: 'Vince', style: 'shark', style_label: 'Shark', catchphrase: 'Business is war.', respects: 'draw', despises: 'weakness' },
      grudges: [],
      next_talk_date: '2026-05-20',
      truce_until: null,
      shows: [],
    }],
    talks: [{
      id: 'rt1',
      rival_federation_id: 'rf1',
      approach: 'respect',
      words: null,
      outcome: 'cool',
      outcome_label: 'Cool reception',
      regard_change: 2,
      reply: 'Keep your eyes on your own territory.',
      voiced_by_ai: true,
      game_date: '2026-05-14',
    }],
  });
  render(<RivalsPanel worldId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: /Vince/ }));
  expect(screen.getByTestId('provenance-badge').textContent).toBe('Written by AI');
});

it('shows provenance on AwayDigestPanel', async () => {
  vi.spyOn(api, 'getAwayDigest').mockResolvedValue({
    world_id: 'w1',
    days_away: 3,
    since_tick: 0,
    until_tick: 3,
    since_date: '2026-05-11',
    until_date: '2026-05-14',
    opener: 'Three wild days while you were out.',
    written_by_ai: true,
    sections: {
      results: { lines: ['Friday Night Clash drew 4.82'], more: 0 },
      waiting: { lines: [], more: 0 },
      lost: { lines: [], more: 0 },
      rivals: { lines: [], more: 0 },
    },
  });
  render(<AwayDigestPanel worldId="w1" kind="promoter" />);
  await screen.findByText('Three wild days while you were out.');
  expect(screen.getByTestId('provenance-badge').textContent).toBe('Written by AI');
});
