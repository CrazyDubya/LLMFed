// The promoter's screens, their addresses and how the menu groups them.

export type TabKey = 'warroom' | 'lockerroom' | 'creative' | 'roster' | 'freeagents' | 'talent' | 'shows' | 'titles' | 'storylines' | 'factions' | 'relationships' | 'news' | 'business' | 'assistant' | 'workshop' | 'franchise' | 'eras' | 'world' | 'analytics';

export const TAB_LABELS: Record<TabKey, string> = {
  warroom: 'War Room',
  lockerroom: 'Locker Room',
  creative: 'Creative',
  roster: 'Roster',
  freeagents: 'Free Agents',
  talent: 'Talent Offers',
  shows: 'Shows',
  titles: 'Titles',
  storylines: 'Storylines',
  factions: 'Factions',
  relationships: 'Relationships',
  news: 'News',
  business: 'Business Office',
  assistant: 'Assistant',
  workshop: 'Create & Edit',
  franchise: 'Franchise',
  eras: 'Eras',
  world: 'World',
  analytics: 'Analytics',
};

// Each screen has its own address, so Back, refresh and shared links land
// on the same screen. The War Room is the bare /promoter address.
const TAB_SLUGS: Record<TabKey, string> = {
  warroom: '',
  lockerroom: 'locker-room',
  creative: 'creative',
  roster: 'roster',
  freeagents: 'free-agents',
  talent: 'talent-offers',
  shows: 'shows',
  titles: 'titles',
  storylines: 'storylines',
  factions: 'factions',
  relationships: 'relationships',
  news: 'news',
  business: 'business',
  assistant: 'assistant',
  workshop: 'create',
  franchise: 'franchise',
  eras: 'eras',
  world: 'world',
  analytics: 'analytics',
};

export function tabPath(tab: TabKey): string {
  return tab === 'warroom' ? '/promoter' : `/promoter/${TAB_SLUGS[tab]}`;
}

/** The screen for an address segment; null when the segment is unknown. */
export function tabFromSlug(slug: string | undefined): TabKey | null {
  if (!slug) return 'warroom';
  const match = (Object.keys(TAB_SLUGS) as TabKey[]).find(key => key !== 'warroom' && TAB_SLUGS[key] === slug);
  return match ?? null;
}

export type GroupKey = 'home' | 'roster' | 'shows' | 'story' | 'world';

/** A menu entry: one of the dashboard's screens, a separate page, or a quick drawer action. */
export type ScreenAction = 'dreammatch';
export type ScreenEntry = { tab: TabKey } | { href: string; label: string } | { action: ScreenAction; label: string };

export interface ScreenGroup {
  key: GroupKey;
  label: string;
  screens: ScreenEntry[];
}

// Five groups: the phone's bottom bar shows one button per group, and the
// desktop sidebar lists every screen under its group's heading.
export const SCREEN_GROUPS: ScreenGroup[] = [
  { key: 'home', label: 'Home', screens: [{ tab: 'warroom' }] },
  { key: 'roster', label: 'Roster', screens: [{ tab: 'roster' }, { tab: 'freeagents' }, { tab: 'talent' }, { tab: 'lockerroom' }, { tab: 'workshop' }] },
  { key: 'shows', label: 'Shows', screens: [{ tab: 'shows' }, { tab: 'titles' }, { href: '/tournaments', label: 'Tournaments' }, { action: 'dreammatch', label: 'Dream Match' }] },
  { key: 'story', label: 'Story', screens: [{ tab: 'creative' }, { tab: 'assistant' }, { tab: 'storylines' }, { tab: 'factions' }, { tab: 'relationships' }] },
  { key: 'world', label: 'World', screens: [{ tab: 'world' }, { tab: 'franchise' }, { tab: 'eras' }, { tab: 'business' }, { tab: 'news' }, { tab: 'analytics' }, { href: '/records', label: 'Record book' }] },
];

export function groupOf(tab: TabKey): ScreenGroup {
  return SCREEN_GROUPS.find(g => g.screens.some(s => 'tab' in s && s.tab === tab)) ?? SCREEN_GROUPS[0];
}
