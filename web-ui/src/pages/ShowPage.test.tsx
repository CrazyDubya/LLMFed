// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type ShowPage as ShowPageData, type TitlePage as TitlePageData } from '../api/client';
import { AuthProvider } from '../context/AuthContext';
import { GameProvider } from '../context/GameContext';
import ShowPage from './ShowPage';
import TitlePage from './TitlePage';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

const played: ShowPageData = {
  show_id: 's1', world_id: 'w1', name: 'Fall Brawl', federation: 'Pro Wrestling World', federation_short: 'PWW',
  game_date: '2027-10-02', venue: 'Civic Arena', capacity: 8000, show_type: 'ppv', status: 'completed',
  overall_rating: 3.9, attendance: 7800,
  segments: [
    { segment_id: 'g1', position: 1, type: 'match', title: 'Cole vs Dax', championship_id: null, championship: null,
      names: ['Cole', 'Dax'], rating: 3.2, winners: ['Cole'], finish: null },
    { segment_id: 'g2', position: 2, type: 'match', title: 'Ace vs Bolt (title match)', championship_id: 't1',
      championship: 'World Title', names: ['Ace', 'Bolt'], rating: 4.4, winners: ['Bolt'], finish: 'Bolt pinned Ace.' },
  ],
  title_changes: [{ championship_id: 't1', championship: 'World Title', new_champion: 'Bolt' }],
  star_of_the_night: { names: ['Bolt'], match: 'Ace vs Bolt', rating: 4.4 },
  poster: { headline: 'Fall Brawl', federation: 'PWW', date: '2027-10-02', venue: 'Civic Arena',
    main_event: ['Ace', 'Bolt'], main_event_title: 'World Title', undercard: ['Cole vs Dax'], result: 'Bolt won' },
};

function renderAt(path: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthProvider>
        <GameProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/show/:showId/page" element={<ShowPage />} />
              <Route path="/titles/:championshipId" element={<TitlePage />} />
            </Routes>
          </MemoryRouter>
        </GameProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

it('shows the poster, the results and the title change, and copies the link', async () => {
  vi.spyOn(api, 'getShowPage').mockResolvedValue(played);
  const write = vi.fn(async () => undefined);
  Object.defineProperty(navigator, 'clipboard', { value: { writeText: write }, configurable: true });
  renderAt('/show/s1/page');
  expect(await screen.findByRole('heading', { name: 'Fall Brawl' })).toBeTruthy();
  expect(screen.getByRole('img', { name: 'Poster for Fall Brawl' })).toBeTruthy();
  expect(screen.getByText('BOLT WON')).toBeTruthy();
  expect(screen.getByText('Bolt won. Bolt pinned Ace.')).toBeTruthy();
  expect(screen.getAllByRole('link', { name: 'World Title' })[0].getAttribute('href')).toBe('/titles/t1');
  fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
  expect(await screen.findByText('Link copied. Anyone signed in to LLMFed can open it.')).toBeTruthy();
  expect(write).toHaveBeenCalled();
});

it('keeps an upcoming show to its card', async () => {
  vi.spyOn(api, 'getShowPage').mockResolvedValue({
    ...played, status: 'upcoming', overall_rating: null, attendance: null, title_changes: [], star_of_the_night: null,
    segments: played.segments.map(s => ({ ...s, rating: undefined, winners: undefined, finish: undefined })),
    poster: { ...played.poster, result: null },
  });
  renderAt('/show/s1/page');
  expect(await screen.findByText('Coming up. Results appear once it runs.')).toBeTruthy();
  expect(screen.queryByText(/won\./)).toBeNull();
  expect(screen.queryByText('BOLT WON')).toBeNull();
  expect(screen.getByText('ALSO ON THE CARD')).toBeTruthy();
});

it('shows what was on the line and what it did', async () => {
  vi.spyOn(api, 'getShowPage').mockResolvedValue({
    ...played,
    segments: [{ ...played.segments[0], stakes: 'Loser Leaves Town',
      stakes_result: 'Dax lost to Cole and has to leave town until 2027-11-01.' }],
  });
  renderAt('/show/s1/page');
  expect((await screen.findByTestId('segment-stakes')).textContent).toBe('On the line: Loser Leaves Town');
  expect(screen.getByText('Dax lost to Cole and has to leave town until 2027-11-01.')).toBeTruthy();
});

it('marks a controversial result', async () => {
  vi.spyOn(api, 'getShowPage').mockResolvedValue({
    ...played,
    segments: [{ ...played.segments[0], controversy: "Replays show Earl Hebner's count on Dax was fast." }],
  });
  renderAt('/show/s1/page');
  expect((await screen.findByTestId('segment-controversy')).textContent)
    .toBe("Controversial: Replays show Earl Hebner's count on Dax was fast.");
});

it('lists a title lineage', async () => {
  const title: TitlePageData = {
    championship_id: 't1', world_id: 'w1', name: 'World Title', federation: 'Pro Wrestling World', prestige: 80,
    is_active: true, current_holder: 'Bolt',
    reigns: [
      { wrestler_id: 'b', wrestler: 'Bolt', reign_start: '2027-10-02', reign_end: null, days: 10, current: true,
        defenses: 0, how_won: 'pinfall' },
      { wrestler_id: 'a', wrestler: 'Ace', reign_start: '2027-01-01', reign_end: '2027-10-02', days: 274, current: false,
        defenses: 5, how_won: null },
    ],
    longest_reign: { wrestler: 'Ace', days: 274 }, most_reigns: null,
  };
  vi.spyOn(api, 'getTitlePage').mockResolvedValue(title);
  renderAt('/titles/t1');
  expect(await screen.findByRole('heading', { name: 'World Title' })).toBeTruthy();
  expect(screen.getByText('Longest reign: Ace, 274 days')).toBeTruthy();
  expect(screen.getByText(/2027-01-01 to 2027-10-02/)).toBeTruthy();
});

it('links star of the night, title change winner, and segment winners when wrestler IDs are provided', async () => {
  vi.spyOn(api, 'getShowPage').mockResolvedValue({
    ...played,
    segments: [
      { ...played.segments[0], winner_ids: ['w-cole'] },
      { ...played.segments[1], winner_ids: ['w-bolt'] },
    ],
    title_changes: [{ ...played.title_changes[0], new_champion_id: 'w-bolt' }],
    star_of_the_night: { ...played.star_of_the_night!, wrestler_ids: ['w-bolt'] },
  });
  renderAt('/show/s1/page');
  expect(await screen.findByRole('heading', { name: 'Fall Brawl' })).toBeTruthy();
  const boltLinks = screen.getAllByRole('link', { name: 'Bolt' });
  expect(boltLinks).toHaveLength(3);
  for (const link of boltLinks) expect(link.getAttribute('href')).toBe('/wrestlers/w-bolt');
  const coleLink = screen.getByRole('link', { name: 'Cole' });
  expect(coleLink.getAttribute('href')).toBe('/wrestlers/w-cole');
});

it('renders full storytelling on a completed show page and hides spoilers on an upcoming PPV while keeping hype', async () => {
  const fullShow: ShowPageData = {
    ...played,
    hype: [
      { storyline_id: 'feud-1', name: 'Ace vs Bolt', text: 'Previously on the road to Fall Brawl.', source: 'template' },
    ],
    quarter_hours: [
      {
        segment_id: 'g1', position: 1, segment_type: 'match', minute: 15,
        label: 'Cole vs Dax', viewers: 1100000, delta: -40000, change: -3.5, mark: 'lost_most',
      },
      {
        segment_id: 'g2', position: 2, segment_type: 'match', minute: 45,
        label: 'Ace vs Bolt', viewers: 1500000, delta: 400000, change: 36.4, mark: 'gained_most',
      },
    ],
    house_report: {
      region: 'South',
      rust_shaken_off: ['Cole'],
      pairings: [
        { match_id: 'm1', wrestler_ids: ['a', 'b'], wrestlers: ['Ace', 'Bolt'], rating: 4.4, verdict: 'worth a TV slot' },
      ],
    },
    segments: [
      {
        ...played.segments[0],
        crowd_reaction: 'pop',
        story: { beats: ['shine', 'hope'], finish_fit: 'clean', rating_change: 0.2 },
        order: {
          kind: 'elimination_chamber',
          entries: [
            { id: 'c', name: 'Cole', minute: 0 },
            { id: 'd', name: 'Dax', minute: 4, pod: 1 },
          ],
          eliminations: [
            { id: 'd', name: 'Dax', by_id: 'c', by_name: 'Cole', minute: 11, how: 'pinfall' },
          ],
        },
        chant: {
          match_id: 'm1', crowd_heat: 84, rating: 3.2, finish_type: 'pinfall',
          is_title_match: false, stipulation: null, winner_name: 'Cole', fan_mix: { smark: 4000 },
        },
      },
      played.segments[1],
    ],
  };

  vi.spyOn(api, 'getShowPage').mockResolvedValueOnce(fullShow);
  renderAt('/show/s1/page');

  expect(await screen.findByRole('region', { name: 'Previously on' })).toBeTruthy();
  expect(screen.getByText('Previously on the road to Fall Brawl.')).toBeTruthy();
  expect(screen.getByText('pop')).toBeTruthy();
  expect(screen.getByText(/Cole \(started\), Dax \(pod 1, 4 min\)/)).toBeTruthy();
  expect(screen.getByText(/Dax by Cole \(11 min\)/)).toBeTruthy();
  expect(screen.getByText(/Hit a shine and hope spots/)).toBeTruthy();
  expect(screen.getByRole('region', { name: 'Chant meter' })).toBeTruthy();
  expect(screen.getByRole('region', { name: 'Viewers by segment' })).toBeTruthy();
  expect(screen.getByRole('region', { name: 'House show report' })).toBeTruthy();

  cleanup();

  // Upcoming PPV keeps hype packages but hides all post-match and post-show storytelling.
  vi.spyOn(api, 'getShowPage').mockResolvedValueOnce({
    ...fullShow,
    status: 'upcoming',
    overall_rating: null,
    attendance: null,
    title_changes: [],
    star_of_the_night: null,
    poster: { ...fullShow.poster, result: null },
  });
  renderAt('/show/s1/page');

  expect(await screen.findByRole('region', { name: 'Previously on' })).toBeTruthy();
  expect(screen.queryByText('pop')).toBeNull();
  expect(screen.queryByText(/Hit a shine/)).toBeNull();
  expect(screen.queryByText(/Cole \(started\)/)).toBeNull();
  expect(screen.queryByRole('region', { name: 'Chant meter' })).toBeNull();
  expect(screen.queryByRole('region', { name: 'Viewers by segment' })).toBeNull();
  expect(screen.queryByRole('region', { name: 'House show report' })).toBeNull();
});

it('saves the results as a text file once the show has run', async () => {
  vi.spyOn(api, 'getShowPage').mockResolvedValue(played);
  const sheet = vi.spyOn(api, 'getResultsSheet').mockResolvedValue('Fall Brawl\n');
  const names: string[] = [];
  vi.stubGlobal('URL', { ...URL, createObjectURL: () => 'blob:x', revokeObjectURL: () => undefined });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    names.push(this.download);
  });
  renderAt('/show/s1/page');
  fireEvent.click(await screen.findByRole('button', { name: 'Results as text' }));
  await vi.waitFor(() => expect(names).toEqual(['fall-brawl-results.txt']));
  expect(sheet).toHaveBeenCalledWith('s1');
  vi.unstubAllGlobals();
});
