// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, expect, it, vi } from 'vitest';
import PromoterShell from './PromoterShell';
import type { TabKey } from '../pages/promoterScreens';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stubWidth(wide: boolean) {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: wide,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

function renderShell(tab: TabKey, badge = 0) {
  return render(
    <MemoryRouter>
      <PromoterShell tab={tab} header={<header>Header</header>} groupBadge={{ roster: badge }}>
        <div>Screen</div>
      </PromoterShell>
    </MemoryRouter>,
  );
}

it('lists every screen under its group in the sidebar on a wide window', () => {
  stubWidth(true);
  renderShell('titles');
  const nav = within(screen.getByRole('navigation', { name: 'Promoter screens' }));
  for (const name of ['War Room', 'Roster', 'Free Agents', 'Talent Offers', 'Locker Room', 'Shows', 'Titles',
    'Tournaments', 'Creative', 'Storylines', 'Factions', 'Relationships', 'News', 'Analytics']) {
    expect(nav.getByRole('link', { name })).toBeTruthy();
  }
  expect(nav.getByRole('link', { name: 'Analytics' }).getAttribute('href')).toBe('/promoter/analytics');
  expect(nav.getByRole('link', { name: 'Titles' }).getAttribute('aria-current')).toBe('page');
  expect(nav.getByRole('link', { name: 'Tournaments' }).getAttribute('href')).toBe('/tournaments');
  expect(screen.queryByRole('navigation', { name: 'Promoter sections' })).toBeNull();
});

it('shows a five-button bottom bar and the group\'s screens on a phone', () => {
  stubWidth(false);
  renderShell('freeagents', 2);
  expect(screen.queryByRole('navigation', { name: 'Promoter screens' })).toBeNull();

  const bar = within(screen.getByRole('navigation', { name: 'Promoter sections' }));
  const buttons = bar.getAllByRole('link');
  expect(buttons.map(b => b.textContent?.replace(/\d+$/, ''))).toEqual(['Home', 'Roster', 'Shows', 'Story', 'World']);
  const roster = bar.getByRole('link', { name: /Roster/ });
  expect(roster.getAttribute('aria-current')).toBe('page');
  // The current group's button keeps the screen you are on.
  expect(roster.getAttribute('href')).toBe('/promoter/free-agents');
  expect(within(roster).getByLabelText('2 waiting')).toBeTruthy();
  // Other groups open their first screen.
  expect(bar.getByRole('link', { name: 'Story' }).getAttribute('href')).toBe('/promoter/creative');
  expect(bar.getByRole('link', { name: 'Home' }).getAttribute('href')).toBe('/promoter');

  const sub = within(screen.getByRole('navigation', { name: 'Roster screens' }));
  expect(sub.getAllByRole('link').map(l => l.textContent)).toEqual(['Roster', 'Free Agents', 'Talent Offers', 'Locker Room', 'Create & Edit']);
  expect(sub.getByRole('link', { name: 'Free Agents' }).getAttribute('aria-current')).toBe('page');
});

it('skips the screen row for a group with one screen', () => {
  stubWidth(false);
  renderShell('warroom');
  expect(screen.queryByRole('navigation', { name: 'Home screens' })).toBeNull();
  expect(screen.getByText('Screen')).toBeTruthy();
});

it('renders SkipLink before the sidebar and a single focusable main landmark on desktop', () => {
  stubWidth(true);
  renderShell('warroom');
  const skip = screen.getByRole('link', { name: 'Skip to main content' });
  const mains = screen.getAllByRole('main');
  expect(skip.getAttribute('href')).toBe('#main-content');
  expect(mains).toHaveLength(1);
  expect(mains[0].id).toBe('main-content');
  expect(mains[0].tabIndex).toBe(-1);
  expect(mains[0].contains(screen.getByRole('banner'))).toBe(false);
  const aside = screen.getByRole('complementary');
  expect(skip.compareDocumentPosition(aside) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it('renders SkipLink before the header and a single focusable main landmark on mobile', () => {
  stubWidth(false);
  renderShell('freeagents');
  const skip = screen.getByRole('link', { name: 'Skip to main content' });
  const mains = screen.getAllByRole('main');
  const banner = screen.getByRole('banner');
  expect(skip.getAttribute('href')).toBe('#main-content');
  expect(mains).toHaveLength(1);
  expect(mains[0].id).toBe('main-content');
  expect(mains[0].tabIndex).toBe(-1);
  expect(mains[0].contains(banner)).toBe(false);
  expect(skip.compareDocumentPosition(banner) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});
