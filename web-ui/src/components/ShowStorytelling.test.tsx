// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it } from 'vitest';
import {
  CrowdReactionBadge,
  HypePackagesSection,
  MatchStoryNotes,
  PostShowStorytelling,
  SegmentChantMeter,
} from './ShowStorytelling';

afterEach(() => {
  cleanup();
});

it('renders crowd reaction badges with consistent tone colors and hides null', () => {
  const { container, rerender } = render(<CrowdReactionBadge reaction={null} />);
  expect(container.innerHTML).toBe('');

  rerender(<CrowdReactionBadge reaction="pop" />);
  expect(screen.getByText('pop').className).toContain('text-green-400');

  rerender(<CrowdReactionBadge reaction="rejected" />);
  expect(screen.getByText('rejected').className).toContain('text-orange-400');
});

it('renders entrances, eliminations, and story summary when present', () => {
  render(
    <MatchStoryNotes
      story={{ beats: ['shine', 'comeback'], finish_fit: 'payoff', rating_change: 0.25 }}
      order={{
        kind: 'elimination_chamber',
        entries: [
          { id: 'a', name: 'Ace', minute: 0 },
          { id: 'b', name: 'Bolt', minute: 5, pod: 1 },
        ],
        eliminations: [
          { id: 'b', name: 'Bolt', by_id: 'a', by_name: 'Ace', minute: 12, how: 'pinfall' },
        ],
      }}
      compact
    />,
  );
  expect(screen.getByText(/Entrances:/).parentElement?.textContent).toContain('Ace (started), Bolt (pod 1, 5 min)');
  expect(screen.getByText(/Eliminated:/).parentElement?.textContent).toContain('Bolt by Ace (12 min)');
  expect(screen.getByText(/Story:/).parentElement?.textContent).toContain('Hit a shine and a comeback, payoff (+0.25 stars).');
});

it('renders chant meter, post-show storytelling panels, and hype packages', () => {
  render(
    <MemoryRouter>
      <SegmentChantMeter
        chant={{
          match_id: 'm1',
          crowd_heat: 85,
          rating: 4.5,
          finish_type: 'pinfall',
          is_title_match: true,
          stipulation: null,
          winner_name: 'Ace',
          fan_mix: { smark: 5000 },
        }}
      />
      <PostShowStorytelling
        quarterHours={[
          {
            segment_id: 's1', position: 1, segment_type: 'match', minute: 15,
            label: 'Opener', viewers: 1200000, delta: 80000, change: 7.1, mark: 'gained_most',
          },
        ]}
        houseReport={{
          region: 'Midwest',
          rust_shaken_off: ['Ace'],
          pairings: [
            { match_id: 'm1', wrestler_ids: ['a', 'b'], wrestlers: ['Ace', 'Bolt'], rating: 4.1, verdict: 'worth a TV slot' },
          ],
        }}
      />
      <HypePackagesSection
        packages={[
          { storyline_id: 'feud-1', name: 'Title Feud', text: 'Previously on the road to Grand Slam.', source: 'template' },
        ]}
      />
    </MemoryRouter>,
  );

  expect(screen.getByRole('region', { name: 'Chant meter' })).toBeTruthy();
  expect(screen.getByRole('region', { name: 'Viewers by segment' })).toBeTruthy();
  expect(screen.getByRole('region', { name: 'House show report' })).toBeTruthy();
  expect(screen.getByRole('region', { name: 'Previously on' })).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Previously on Title Feud' }).getAttribute('href')).toBe('/feuds/feud-1');
});
