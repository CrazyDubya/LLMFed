// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import AnalyticsTab, { type AnalyticsTabProps } from './AnalyticsTab';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const WORLD_SUMMARY = {
  world_id: 'w1',
  name: 'Ironclad Universe',
  game_date: '2026-06-14',
  tick: 165,
  federations: 4,
  wrestlers: 68,
  active_contracts: 54,
  shows_completed: 42,
  total_matches: 218,
  active_storylines: 9,
};

const FED_HEALTH = {
  federation_id: 'f1',
  name: 'Ironclad Pro Wrestling',
  roster_count: 18,
  balance: 482500,
  shows_completed: 14,
  avg_show_rating: 4.12,
  avg_tv_rating: 3.85,
  avg_gate_revenue: 42800,
  total_gate_revenue: 599200,
};

const QUALITY_FED = {
  total_matches: 74,
  avg_rating: 3.88,
  min_rating: 2.0,
  max_rating: 4.75,
  distribution: { '4.5': 12, '4.0': 25, '3.5': 19, '3.0': 11, '2.5': 5, '2.0': 2 },
};

const QUALITY_WORLD = {
  total_matches: 218,
  avg_rating: 3.64,
  min_rating: 1.5,
  max_rating: 4.75,
  distribution: { '4.5': 20, '4.0': 60, '3.5': 70, '3.0': 40, '2.5': 18, '2.0': 8, '1.5': 2 },
};

const LEADERBOARD = [
  { wrestler_id: 'wr-1', name: 'Vance Sterling', total_matches: 13, wins: 11, win_rate: 0.846, avg_match_rating: 4.42 },
  { wrestler_id: 'wr-2', name: 'Elena Cruz', total_matches: 14, wins: 11, win_rate: 0.786, avg_match_rating: 4.35 },
];

const WRESTLER_PERF: Record<string, unknown> = {
  'wr-1': {
    wrestler_id: 'wr-1',
    name: 'Vance Sterling',
    total_matches: 13,
    wins: 11,
    losses: 2,
    draws: 0,
    win_rate: 0.846,
    avg_match_rating: 4.42,
    best_match_rating: 4.75,
    recent_matches: [
      { match_id: 'm-1', match_type: 'steel_cage', result: 'win', rating: 4.75, crowd_heat: 94 },
      { match_id: 'm-2', match_type: 'singles', result: 'loss', rating: 4.25, crowd_heat: 82 },
    ],
  },
  'wr-2': {
    wrestler_id: 'wr-2',
    name: 'Elena Cruz',
    total_matches: 14,
    wins: 11,
    losses: 3,
    draws: 0,
    win_rate: 0.786,
    avg_match_rating: 4.35,
    best_match_rating: 4.75,
    recent_matches: [
      { match_id: 'm-3', match_type: 'no_dq', result: 'win', rating: 4.5, crowd_heat: 89 },
    ],
  },
  'wr-3': {
    wrestler_id: 'wr-3',
    name: 'Akira Sato',
    total_matches: 6,
    wins: 4,
    losses: 1,
    draws: 1,
    win_rate: 0.667,
    avg_match_rating: 4.22,
    best_match_rating: 4.6,
    recent_matches: [],
  },
};

const LLM_USAGE = {
  request_count: 42,
  total_prompt_tokens: 12000,
  total_completion_tokens: 4500,
  total_tokens: 16500,
  total_cost_usd: 0.18,
  lifetime_request_count: 142,
  lifetime_cost_usd: 0.48,
  soft_limit_usd: 2.5,
  hard_limit_usd: 5.0,
  is_over_soft_limit: false,
};

function makeFetchMock(overrides: Partial<Record<string, () => Response>> = {}) {
  return vi.fn(async (url: string) => {
    for (const [pattern, responder] of Object.entries(overrides)) {
      if (responder && url.includes(pattern)) {
        return responder();
      }
    }
    if (url === '/game/analytics/world/w1/summary') return Response.json(WORLD_SUMMARY);
    if (url === '/game/analytics/world/w1/federation/f1') return Response.json(FED_HEALTH);
    if (url === '/game/analytics/world/w1/match-quality?federation_id=f1') return Response.json(QUALITY_FED);
    if (url === '/game/analytics/world/w1/match-quality') return Response.json(QUALITY_WORLD);
    if (url.startsWith('/game/analytics/world/w1/leaderboard')) return Response.json(LEADERBOARD);
    if (url.startsWith('/game/analytics/world/w1/wrestler/')) {
      const id = url.split('/wrestler/')[1].split('?')[0];
      return Response.json(WRESTLER_PERF[id] ?? { detail: 'Not found' }, { status: WRESTLER_PERF[id] ? 200 : 404 });
    }
    if (url === '/game/analytics/llm-usage') return Response.json(LLM_USAGE);
    return Response.json({ detail: `Unexpected URL: ${url}` }, { status: 404 });
  });
}

function renderTab(props: Partial<AnalyticsTabProps> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const defaultProps: AnalyticsTabProps = {
    worldId: 'w1',
    federationId: 'f1',
    federationName: 'Ironclad Pro Wrestling',
    dayKey: '2026-06-14',
    roster: [
      { id: 'wr-1', name: 'Vance Sterling' },
      { id: 'wr-2', name: 'Elena Cruz' },
      { id: 'wr-3', name: 'Akira Sato' },
    ],
    ...props,
  };
  const utils = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AnalyticsTab {...defaultProps} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...utils, client, defaultProps };
}

describe('AnalyticsTab', () => {
  it('renders all six analytics sections with verified backend data', async () => {
    vi.stubGlobal('fetch', makeFetchMock());
    renderTab();

    // 1. World summary strip
    const summary = within(await screen.findByRole('region', { name: 'World summary' }));
    expect(await summary.findByText('2026-06-14 (Tick 165)')).toBeTruthy();
    expect(summary.getByText('4 Federations')).toBeTruthy();
    expect(summary.getByText('68 Wrestlers')).toBeTruthy();
    expect(summary.getByText('54 Active Contracts')).toBeTruthy();
    expect(summary.getByText('42 Shows Completed')).toBeTruthy();
    expect(summary.getByText('218 Matches')).toBeTruthy();
    expect(summary.getByText('9 Active Storylines')).toBeTruthy();

    // 2. Federation health
    const health = within(screen.getByRole('region', { name: 'Federation Health' }));
    expect(await health.findByText('$482,500')).toBeTruthy();
    expect(health.getByText('4.12 / 5')).toBeTruthy();
    expect(health.getByText('3.85')).toBeTruthy();
    expect(health.getByText('$42,800')).toBeTruthy();
    expect(health.getByText('$599,200')).toBeTruthy();

    // 3. Match quality (defaults to My Federation)
    const quality = within(screen.getByRole('region', { name: 'Match Quality' }));
    expect(await quality.findByText(/74 matches/)).toBeTruthy();
    expect(quality.getByLabelText('4.0 stars: 25 matches')).toBeTruthy();

    // 4. Top performers & 5. Wrestler performance (auto-selects first performer)
    const leaderboard = within(screen.getByRole('region', { name: 'Top Performers' }));
    expect(await leaderboard.findByText('Vance Sterling')).toBeTruthy();
    expect(leaderboard.getByText('Elena Cruz')).toBeTruthy();

    const perf = within(screen.getByRole('region', { name: /Wrestler Performance/ }));
    expect(await perf.findByText('11-2-0')).toBeTruthy();
    expect(perf.getByText('STEEL CAGE')).toBeTruthy();
    expect(perf.getByLabelText('Crowd heat 94%')).toBeTruthy();

    // 6. Server LLM usage footer (collapsed by default)
    const llm = within(screen.getByRole('region', { name: /Server LLM Usage/ }));
    expect(await llm.findByText(/142 API calls/)).toBeTruthy();
    expect(llm.getByText(/\$0\.4800 spent/)).toBeTruthy();
    expect(llm.getByText(/\$4\.52 budget remaining/)).toBeTruthy();
  });

  it('toggles Match Quality between My Federation and Full World', async () => {
    const fetchMock = makeFetchMock();
    vi.stubGlobal('fetch', fetchMock);
    renderTab();

    const quality = within(screen.getByRole('region', { name: 'Match Quality' }));
    expect(await quality.findByText(/74 matches/)).toBeTruthy();

    fireEvent.click(quality.getByRole('button', { name: 'Full World' }));
    expect(await quality.findByText(/218 matches/)).toBeTruthy();
    expect(quality.getByLabelText('1.5 stars: 2 matches')).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledWith('/game/analytics/world/w1/match-quality', expect.anything());
  });

  it('refetches leaderboard when sort metric or limit changes and updates wrestler inspector on row click or roster select', async () => {
    const fetchMock = makeFetchMock();
    vi.stubGlobal('fetch', fetchMock);
    renderTab();

    const leaderboard = within(screen.getByRole('region', { name: 'Top Performers' }));
    await leaderboard.findByText('Vance Sterling');

    fireEvent.click(leaderboard.getByRole('button', { name: 'Avg Rating' }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/game/analytics/world/w1/leaderboard?metric=avg_match_rating&limit=10',
        expect.anything(),
      );
    });

    fireEvent.change(leaderboard.getByLabelText('Leaderboard limit'), { target: { value: '25' } });
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/game/analytics/world/w1/leaderboard?metric=avg_match_rating&limit=25',
        expect.anything(),
      );
    });

    fireEvent.click(leaderboard.getByRole('button', { name: 'Elena Cruz' }));
    const perf = within(screen.getByRole('region', { name: /Wrestler Performance/ }));
    expect(await perf.findByText('11-3-0')).toBeTruthy();
    expect(perf.getByText('NO DQ')).toBeTruthy();

    fireEvent.change(perf.getByLabelText('Inspect roster wrestler'), { target: { value: 'wr-3' } });
    expect(await perf.findByText('4-1-1')).toBeTruthy();
    expect(perf.getByText(/No completed matches recorded for Akira Sato/)).toBeTruthy();
  });

  it('shows an explicit 403 access notice on Federation Health and isolates LLM usage errors without hiding other panels', async () => {
    vi.stubGlobal(
      'fetch',
      makeFetchMock({
        '/federation/f1': () => Response.json({ detail: 'Forbidden' }, { status: 403 }),
        '/llm-usage': () => Response.json({ detail: 'Tracker unavailable' }, { status: 503 }),
      }),
    );
    renderTab();

    const health = within(screen.getByRole('region', { name: 'Federation Health' }));
    expect(await health.findByText(/Access restricted \(403\)/)).toBeTruthy();

    const llm = within(screen.getByRole('region', { name: /Server LLM Usage/ }));
    expect(await llm.findByText(/Unavailable/)).toBeTruthy();

    // Other panels still render normally
    const summary = within(screen.getByRole('region', { name: 'World summary' }));
    expect(await summary.findByText('4 Federations')).toBeTruthy();
    const quality = within(screen.getByRole('region', { name: 'Match Quality' }));
    expect(await quality.findByText(/74 matches/)).toBeTruthy();
  });

  it('expands and collapses Server LLM Usage with global-vs-per-world distinction', async () => {
    vi.stubGlobal('fetch', makeFetchMock());
    renderTab();

    const llm = within(screen.getByRole('region', { name: /Server LLM Usage/ }));
    await llm.findByText(/142 API calls/);

    fireEvent.click(llm.getByRole('button', { name: 'Expand' }));
    expect(llm.getByText(/Server-wide LLM usage across all worlds/)).toBeTruthy();
    expect(llm.getByText('16,500')).toBeTruthy();
    expect(llm.getByText('Within budget')).toBeTruthy();

    fireEvent.click(llm.getByRole('button', { name: 'Collapse' }));
    expect(llm.queryByText(/Server-wide LLM usage across all worlds/)).toBeNull();
  });

  it('invalidates and refetches analytics queries when dayKey changes', async () => {
    const fetchMock = makeFetchMock();
    vi.stubGlobal('fetch', fetchMock);
    const { rerender, client, defaultProps } = renderTab();

    await screen.findByText('2026-06-14 (Tick 165)');
    const summaryCallsBefore = fetchMock.mock.calls.filter(([u]) => u === '/game/analytics/world/w1/summary').length;

    rerender(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <AnalyticsTab {...defaultProps} dayKey="2026-06-15" />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      const summaryCallsAfter = fetchMock.mock.calls.filter(([u]) => u === '/game/analytics/world/w1/summary').length;
      expect(summaryCallsAfter).toBeGreaterThan(summaryCallsBefore);
    });
  });
});
