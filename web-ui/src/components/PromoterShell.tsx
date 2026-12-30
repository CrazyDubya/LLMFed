import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { SkipLink, cx } from './ui';
import { useMediaQuery } from '../hooks/useMediaQuery';
import {
  SCREEN_GROUPS, TAB_LABELS, groupOf, tabPath,
  type GroupKey, type ScreenAction, type ScreenEntry, type TabKey,
} from '../pages/promoterScreens';

interface PromoterShellProps {
  /** The screen being shown. */
  tab: TabKey;
  /** Menu text for a screen, e.g. with a count after it. */
  renderLabel?: (tab: TabKey) => ReactNode;
  /** Small number shown on a group's bottom-bar button. */
  groupBadge?: Partial<Record<GroupKey, number>>;
  /** Triggered when a navigation action button (e.g. Dream Match) is clicked. */
  onAction?: (action: ScreenAction) => void;
  header: ReactNode;
  children: ReactNode;
}

const ICONS: Record<GroupKey, string> = {
  home: 'M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z',
  roster: 'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-7 10a7 7 0 0 1 14 0M17 3.5a4 4 0 0 1 0 7.5M22 21a7 7 0 0 0-4-6.3',
  shows: 'M4 5h16v14H4zM4 9h16M9 5V3M15 5V3',
  story: 'M4 4h11a3 3 0 0 1 3 3v13H7a3 3 0 0 1-3-3zM18 20a2 2 0 0 0 2-2V6M8 9h6M8 13h6',
  world: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3c2.5 2.7 3.5 5.7 3.5 9s-1 6.3-3.5 9c-2.5-2.7-3.5-5.7-3.5-9s1-6.3 3.5-9z',
};

function GroupIcon({ group }: { group: GroupKey }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round">
      <path d={ICONS[group]} />
    </svg>
  );
}

function entryKey(entry: ScreenEntry) {
  if ('tab' in entry) return entry.tab;
  if ('href' in entry) return entry.href;
  return entry.action;
}

/**
 * The promoter's frame: a sidebar listing every screen by group on a wide
 * window, and on a phone a five-button bar along the bottom with the
 * current group's screens in a row under the header.
 */
export default function PromoterShell({ tab, renderLabel, groupBadge = {}, onAction, header, children }: PromoterShellProps) {
  const wide = useMediaQuery('(min-width: 1024px)');
  const current = groupOf(tab);
  const label = (t: TabKey) => renderLabel?.(t) ?? TAB_LABELS[t];

  function entryLink(entry: ScreenEntry, className: (active: boolean) => string, buttonClass = '') {
    if ('action' in entry) {
      return (
        <button
          key={entry.action}
          type="button"
          onClick={() => onAction?.(entry.action)}
          className={cx(buttonClass, className(false))}
        >
          {entry.label}
        </button>
      );
    }
    if ('href' in entry) {
      return <Link key={entry.href} to={entry.href} className={className(false)}>{entry.label}</Link>;
    }
    const active = entry.tab === tab;
    return (
      <Link key={entry.tab} to={tabPath(entry.tab)} aria-current={active ? 'page' : undefined} className={className(active)}>
        {label(entry.tab)}
      </Link>
    );
  }

  if (wide) {
    return (
      <div className="min-h-screen bg-surface flex">
        <SkipLink />
        <aside className="sticky top-0 h-screen w-56 shrink-0 overflow-y-auto border-r border-line bg-inset">
          <nav aria-label="Promoter screens" className="px-3 py-4">
            {SCREEN_GROUPS.map(group => (
              <div key={group.key} className="mb-3">
                <p className="flex items-center gap-2 px-3 pb-1 pt-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
                  <GroupIcon group={group.key} />
                  {group.label}
                </p>
                <ul>
                  {group.screens.map(entry => (
                    <li key={entryKey(entry)}>
                      {entryLink(entry, active => cx(
                        'block border-l-2 px-3 py-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-amber-400',
                        active ? 'border-amber-500 bg-surface font-medium text-amber-300' : 'border-transparent text-gray-300 hover:bg-gray-800/60 hover:text-white',
                      ), 'w-full text-left')}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
        </aside>
        <div className="min-w-0 flex-1">
          {header}
          <main id="main-content" tabIndex={-1} className="focus:outline-none focus-visible:outline-2">
            {children}
          </main>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-surface pb-20">
      <SkipLink />
      {header}
      {current.screens.length > 1 && (
        <nav aria-label={`${current.label} screens`} className="flex gap-2 overflow-x-auto border-b border-line px-4 py-2">
          {current.screens.map(entry => entryLink(entry, active => cx(
            'inline-flex min-h-11 shrink-0 items-center whitespace-nowrap px-4 text-sm font-semibold uppercase tracking-wide focus-visible:outline-2 focus-visible:outline-amber-400',
            active ? 'bg-amber-600 font-medium text-white' : 'bg-gray-800 text-gray-300',
          )))}
        </nav>
      )}
      <main id="main-content" tabIndex={-1} className="focus:outline-none focus-visible:outline-2">
        {children}
      </main>
      <nav
        aria-label="Promoter sections"
        className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t-2 border-paper bg-inset pb-[env(safe-area-inset-bottom)]"
      >
        {SCREEN_GROUPS.map(group => {
          const active = group.key === current.key;
          const first = group.screens[0];
          const to = active ? tabPath(tab) : 'tab' in first ? tabPath(first.tab) : 'href' in first ? first.href : tabPath(tab);
          const badge = groupBadge[group.key] ?? 0;
          return (
            <Link
              key={group.key}
              to={to}
              aria-current={active ? 'page' : undefined}
              className={cx(
                'relative flex min-h-14 flex-col items-center justify-center gap-0.5 text-xs focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-amber-400',
                active ? 'text-amber-400' : 'text-gray-400',
              )}
            >
              <GroupIcon group={group.key} />
              {group.label}
              {badge > 0 && (
                <span className="absolute right-[calc(50%-1.25rem)] top-1.5 rounded-full bg-amber-600 px-1.5 text-[10px] leading-4 text-white" aria-label={`${badge} waiting`}>
                  {badge}
                </span>
              )}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
